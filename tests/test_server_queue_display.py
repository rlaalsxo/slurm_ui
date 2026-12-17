"""Live 탭의 '서버 대기' — Curieus 서버가 동시 실행 한도 때문에 아직 컨트롤러에 넘기지 않은 잡(컨트롤러 /slurm/server-queue).

맨 위 요약 줄이 남은 잡 수(실행 + Slurm 대기 + 클라우드 대기 + 서버 대기)를 보여 준다.
서버 대기를 못 읽어도 컨트롤러 대기열은 그대로 보이고, '0건'이 아니라 '조회 실패'로 적는다.
"""
from urllib.parse import urlsplit

import pytest
import requests

from services import api_client
from services.api_client import LiveQueue
from ui.job_utils import is_borrowed_gpu_job, is_server_queued, live_queue_summary, service_label, source_label

LIVE_JOBS = [
    {"source": "slurm", "state": "R", "job_id": "1"},
    {"source": "slurm", "state": "PD", "job_id": "2"},
    {"source": "slurm", "state": "PD", "job_id": "3", "qos": "laidd"},   # LAIDD 도 Slurm 대기열에 있다
    {"source": "slurm", "state": "CG", "job_id": "4"},                   # 끝나는 중 — 남은 잡이 아니다
    {"source": "vessl", "state": "PD", "job_id": "v-1"},
    {"source": "ncp", "state": "R", "job_id": "ncp-pub-1-abc"},
    {"source": "ncp", "state": "PD", "job_id": "ncp-pub-2-abc"},
    {"source": "ncp", "state": "IDLE", "job_id": "cur-ncp-a"},           # job 없는 서버 줄은 세지 않는다
    {"source": "ncp", "state": "BOOT", "job_id": "cur-ncp-b"},
    {"source": "ncp", "state": "STOP", "job_id": "cur-ncp-c"},
    {"source": "aws", "state": "PD", "job_id": "aws-11868-1f"},
]

SERVER_ROW = {
    "job_id": "q-81234", "internal_job_id": 81234, "partition": "slurm", "name": "boltz_Pub-90", "user": "481",
    "account": "481", "email": "a@x.com", "state": "QD", "time": "2:13:05", "wait_seconds": 7985, "nodes": "-",
    "nodelist": "(동시 실행 한도 대기)", "source": "server", "model_id": "boltz", "plan": "challenge",
}


def test_server_rows_are_labelled_server_and_open_no_log():
    assert source_label("server") == "SERVER"
    assert service_label(SERVER_ROW) == "CHALLENGE"
    assert is_server_queued(SERVER_ROW) and not is_server_queued({"source": "slurm"})
    assert not is_borrowed_gpu_job(SERVER_ROW)


def test_summary_adds_server_waiting_jobs_to_what_the_controller_shows():
    server = {"total": 37, "jobs": [{"wait_seconds": 100}, {"wait_seconds": 7985}, {"wait_seconds": None}]}

    assert live_queue_summary(LIVE_JOBS, server) == (
        "남은 잡 44 = 실행 2 + Slurm 대기 2 + 클라우드 대기 3 + 서버 대기 37 (가장 오래 기다린 것 2:13:05)")


def test_summary_with_no_server_waiting_jobs_has_no_oldest_part():
    assert live_queue_summary([], {"total": 0, "jobs": []}) == (
        "남은 잡 0 = 실행 0 + Slurm 대기 0 + 클라우드 대기 0 + 서버 대기 0")


def test_summary_marks_an_unreadable_server_queue_as_a_lower_bound():
    assert live_queue_summary(LIVE_JOBS, None) == (
        "남은 잡 7 이상 = 실행 2 + Slurm 대기 2 + 클라우드 대기 3 + 서버 대기 ? (조회 실패)")


class _Controller:
    """경로별 응답(값이면 JSON, 예외면 그 예외)을 정하고 받은 요청(경로, 타임아웃)을 기록한다."""

    def __init__(self, routes):
        self.routes, self.calls = routes, []

    def request(self, method, url, timeout=10, **kwargs):
        path = urlsplit(url).path
        self.calls.append((path, timeout))
        outcome = self.routes[path]
        if isinstance(outcome, Exception):
            raise outcome

        class Response:
            def raise_for_status(self):
                pass

            def json(self):
                return outcome

        return Response()


def test_live_queue_brings_controller_jobs_and_server_waiting_jobs(monkeypatch):
    server = {"total": 1, "jobs": [SERVER_ROW]}
    controller = _Controller({"/slurm/queue": [{"job_id": "1"}], "/slurm/server-queue": server})
    monkeypatch.setattr(api_client, "_session", controller)

    assert api_client.get_live_queue() == LiveQueue([{"job_id": "1"}], server, None)
    assert ("/slurm/server-queue", api_client.SERVER_QUEUE_TIMEOUT_SECONDS) in controller.calls


@pytest.mark.parametrize("failure", [requests.ConnectionError("down"), {"jobs": []}, ["not", "a", "dict"]])
def test_server_queue_failure_still_returns_the_controller_jobs(monkeypatch, failure):
    controller = _Controller({"/slurm/queue": [{"job_id": "1"}], "/slurm/server-queue": failure})
    monkeypatch.setattr(api_client, "_session", controller)

    live = api_client.get_live_queue()

    assert live.jobs == [{"job_id": "1"}] and live.server_queue is None and live.server_error


def test_the_controller_reason_is_shown_when_it_gives_one(monkeypatch):
    response = requests.Response()
    response.status_code = 502
    response._content = b'{"status": "error", "message": "server queue unavailable: ConnectError"}'
    failure = requests.HTTPError("502 Server Error", response=response)
    monkeypatch.setattr(api_client, "_session", _Controller({"/slurm/queue": [], "/slurm/server-queue": failure}))

    assert api_client.get_live_queue().server_error == "server queue unavailable: ConnectError"


def test_controller_queue_failure_is_still_an_error(monkeypatch):
    controller = _Controller({"/slurm/queue": requests.ConnectionError("down"),
                              "/slurm/server-queue": {"total": 0, "jobs": []}})
    monkeypatch.setattr(api_client, "_session", controller)

    with pytest.raises(requests.ConnectionError):
        api_client.get_live_queue()


@pytest.fixture
def live_frame(tk_root, monkeypatch):
    from ui import jobs_live

    monkeypatch.setattr(jobs_live.JobsLiveFrame, "fetch_and_render", lambda self: None)
    monkeypatch.setattr(jobs_live.JobsLiveFrame, "start_auto_refresh", lambda self: None)
    frame = jobs_live.JobsLiveFrame(tk_root)
    yield frame
    frame.destroy()


def _lines(frame):
    return [line for line in frame.textbox.get("1.0", "end").splitlines() if line.strip()]


def test_live_tab_shows_summary_then_controller_jobs_then_server_waiting_jobs(live_frame):
    slurm_job = {"job_id": "51234", "source": "slurm", "state": "R", "name": "boltz_Pub-12", "account": "481"}

    live_frame.display_jobs(LiveQueue([slurm_job], {"total": 3, "jobs": [SERVER_ROW]}, None))

    lines = _lines(live_frame)
    assert lines[0] == "남은 잡 4 = 실행 1 + Slurm 대기 0 + 클라우드 대기 0 + 서버 대기 3 (가장 오래 기다린 것 2:13:05)"
    assert lines[1].split()[:3] == ["SOURCE", "SERVICE", "JOBID"]
    slurm_at = next(i for i, line in enumerate(lines) if "51234" in line)
    server_at = next(i for i, line in enumerate(lines) if "q-81234" in line)
    assert slurm_at < server_at
    assert lines[server_at].split()[:3] == ["SERVER", "CHALLENGE", "q-81234"]
    assert " QD " in lines[server_at] and "a@x.com" in lines[server_at]
    assert lines[-1] == "... 서버 대기 2건 더 있음 (목록은 앞 1건만)"
    server_line_index = live_frame.textbox.search("q-81234", "1.0")
    assert "server_queued" in live_frame.textbox._textbox.tag_names(server_line_index)


def test_live_tab_still_shows_controller_jobs_when_the_server_queue_fails(live_frame):
    slurm_job = {"job_id": "51234", "source": "slurm", "state": "PD", "name": "boltz_Pub-12", "account": "481"}

    live_frame.display_jobs(LiveQueue([slurm_job], None, "server queue unavailable: ConnectError"))

    text = "\n".join(_lines(live_frame))
    assert "서버 대기 ? (조회 실패)" in text
    assert "서버 대기열 조회 실패: server queue unavailable: ConnectError" in text
    assert "51234" in text and "q-" not in text
