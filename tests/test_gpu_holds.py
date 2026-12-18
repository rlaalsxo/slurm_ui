"""GPU 한 장 빼기(12-18): 노드 화면에 빼 둔 GPU 를 보이고, 고른 번호로 빼기·돌려주기를 컨트롤러에 보낸다."""
import pytest
import requests

from services import api_client
from ui.gpu_holds import format_gpu_row, format_node_holds, gpu_choices


def test_node_line_summary_lists_holds_by_gpu_number():
    holds = [{"index": 2, "state": "held"}, {"index": 0, "state": "waiting"}]
    assert format_node_holds(holds) == "GPU 빼기: 0 기다리는 중, 2 빼 둠"
    assert format_node_holds([]) == "" and format_node_holds(None) == ""


def test_gpu_rows_show_users_free_gpus_and_how_to_use_a_held_gpu():
    held = {"index": 2, "type": "RTX3080ti", "used": True, "job_id": "302",
            "hold": {"state": "held", "detail": "job 302 가 쥐고 있음", "time_limit": "UNLIMITED"}}
    assert format_gpu_row(held).endswith("docker run --gpus device=2 로 사용")
    still_limited = {**held, "hold": {**held["hold"], "time_limit": "1-00:00:00"}}
    assert "[시간 제한 1-00:00:00" in format_gpu_row(still_limited)
    assert "사용 중   job 100 boltz_11843" in format_gpu_row(
        {"index": 0, "type": "RTX3080ti", "used": True, "job_id": "100", "job_name": "boltz_11843", "hold": None})
    assert format_gpu_row({"index": 1, "type": None, "used": False, "hold": None}) == "GPU 1  -          비어 있음"
    assert "(맡은 job 없음)" in format_gpu_row({"index": 1, "type": "RTX3080ti", "used": True, "hold": None})


def test_choices_follow_the_nodes_gpus():
    assert gpu_choices({"gpus": [{"index": 0}, {"index": 1}]}) == ["0", "1"]
    assert gpu_choices({"gpus": []}) == [] and gpu_choices(None) == []


class Recorder:
    def __init__(self, status=200, body=None):
        self.calls, self.status, self.body = [], status, body if body is not None else {}

    def request(self, method, url, timeout=10, **kwargs):
        self.calls.append((method, url, kwargs.get("headers") or {}))
        status, body = self.status, self.body

        class Response:
            def raise_for_status(self):
                if status >= 400:
                    raise requests.HTTPError(f"{status} error", response=self)

            def json(self):
                return body

        return Response()


def test_gpu_actions_go_to_the_controller_with_the_token(monkeypatch):
    recorder = Recorder(body={"holds": []})
    monkeypatch.setattr(api_client, "_session", recorder)
    monkeypatch.setattr(api_client, "CONTROLLER_TOKEN", "tok")

    api_client.get_node_gpus("connects-3")
    api_client.hold_gpu("connects-3", 2)
    api_client.release_gpu("connects-3", "2")

    assert [(method, url.split("/slurm/")[1]) for method, url, _ in recorder.calls] == [
        ("GET", "node/connects-3/gpus"), ("POST", "node/connects-3/gpu/2/hold"), ("POST", "node/connects-3/gpu/2/release")]
    assert all(headers.get("X-Controller-Token") == "tok" for _, _, headers in recorder.calls)


def test_controller_reason_is_shown_when_a_hold_fails(monkeypatch):
    monkeypatch.setattr(api_client, "_session", Recorder(status=502, body={"detail": "점유 job 제출 실패: boom"}))
    with pytest.raises(RuntimeError, match="점유 job 제출 실패: boom"):
        api_client.hold_gpu("connects-3", 2)


def test_node_list_still_loads_when_the_controller_has_no_gpu_hold_api(monkeypatch):
    monkeypatch.setattr(api_client, "get_nodes_with_telemetry", lambda: [{"name": "connects-3"}, {"name": "connects-5"}])

    def missing():
        raise requests.HTTPError("404 Not Found")
    monkeypatch.setattr(api_client, "get_gpu_holds", missing)
    assert api_client.get_nodes_with_gpu_holds() == [{"name": "connects-3", "gpu_holds": []},
                                                     {"name": "connects-5", "gpu_holds": []}]

    monkeypatch.setattr(api_client, "get_gpu_holds", lambda: [{"node": "connects-3", "index": 2, "state": "held"}])
    nodes = api_client.get_nodes_with_gpu_holds()
    assert nodes[0]["gpu_holds"] == [{"node": "connects-3", "index": 2, "state": "held"}] and nodes[1]["gpu_holds"] == []
