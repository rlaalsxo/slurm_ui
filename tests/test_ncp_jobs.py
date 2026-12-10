"""NCP L4 서버 줄 표시(2026-12-10): 출처 라벨, 줄 색, 실행 중 로그를 열 수 있는 줄."""
import pytest

from ui.job_utils import is_ncp_job, ncp_live_tag, service_label, source_label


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
