"""NCP L4 서버 줄 표시(2026-12-10): 출처 라벨, 줄 색, 실행 중 로그를 열 수 있는 줄."""
import pytest

from ui.job_utils import history_line_tag, is_ncp_job, ncp_exit_summary, ncp_live_tag, service_label, source_label


def test_ncp_rows_are_labelled_ncp():
    assert source_label("ncp") == "NCP"
    assert source_label("vessl") == "VESSL" and source_label(None) == "SLURM"
    assert service_label({"source": "ncp", "job_id": "ncp-a"}) == "NCP"


@pytest.mark.parametrize("state, tag", [
    ("R", "ncp_running"), ("PD", "ncp_pending"), ("IDLE", "ncp_idle"), ("BOOT", "ncp_pending"), ("STOP", "default"),
])
def test_ncp_rows_get_their_own_colors(state, tag):
    assert ncp_live_tag(state) == tag


def test_only_ncp_job_rows_open_the_live_log():
    assert is_ncp_job({"source": "ncp", "job_id": "ncp-pub-77-abc123"})
    assert not is_ncp_job({"source": "ncp", "job_id": "cur-ncp-pub-77-abc123"})   # job 없는 서버 줄
    assert not is_ncp_job({"source": "slurm", "job_id": "4242"})


@pytest.mark.parametrize("state, tag", [
    ("COMPLETED", "ncp_completed"), ("FAILED", "ncp_failed"), ("CANCELLED", "ncp_cancelled"), ("RUNNING", "ncp_default"),
])
def test_ncp_history_rows_get_their_own_colors(state, tag):
    assert history_line_tag({"source": "ncp", "job_id": "ncp-a", "state": state}) == tag


def test_ncp_log_header_shows_server_exit_code_and_reason():
    job = {"source": "ncp", "job_id": "ncp-a", "node_list": "cur-ncp-a", "exit_code": None, "message": "lost_contact"}
    assert ncp_exit_summary(job) == "[NCP] 서버 cur-ncp-a · 종료 코드 - · lost_contact"
    assert ncp_exit_summary({**job, "exit_code": 1, "message": "exit_1"}).endswith("종료 코드 1 · exit_1")
