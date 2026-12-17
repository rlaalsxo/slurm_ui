"""빌린 L4(NCP·AWS) 줄 표시: 출처 라벨, 줄 색, 실행 중 로그를 열 수 있는 줄, 이력 로그 머리줄."""
import pytest

from ui.job_utils import (
    borrowed_exit_summary,
    borrowed_live_tag,
    history_line_tag,
    is_borrowed_gpu_job,
    service_label,
    source_label,
)


def test_borrowed_rows_are_labelled_by_source():
    assert source_label("ncp") == "NCP" and source_label("aws") == "AWS"
    assert source_label("vessl") == "VESSL" and source_label(None) == "SLURM"
    # 실행 위치는 SOURCE 칸, 누구 잡인지는 SERVICE 칸(공모전은 NCP, 실습은 AWS 로 넘친다)
    assert service_label({"source": "ncp", "job_id": "ncp-a", "plan": "challenge"}) == "CHALLENGE"
    assert service_label({"source": "aws", "job_id": "aws-a", "plan": "student"}) == "STUDENT"


@pytest.mark.parametrize("source, state, tag", [
    ("ncp", "R", "ncp_running"), ("ncp", "PD", "ncp_pending"), ("ncp", "IDLE", "ncp_idle"),
    ("ncp", "BOOT", "ncp_pending"), ("ncp", "STOP", "default"),
    ("aws", "R", "aws_running"), ("aws", "PD", "aws_pending"),
])
def test_borrowed_rows_get_their_own_colors(source, state, tag):
    assert borrowed_live_tag(source, state) == tag


def test_only_borrowed_job_rows_open_the_live_log():
    assert is_borrowed_gpu_job({"source": "ncp", "job_id": "ncp-pub-77-abc123"})
    assert is_borrowed_gpu_job({"source": "aws", "job_id": "aws-11868-1f7eeb"})
    assert not is_borrowed_gpu_job({"source": "ncp", "job_id": "cur-ncp-pub-77-abc123"})   # job 없는 서버 줄
    assert not is_borrowed_gpu_job({"source": "slurm", "job_id": "4242"})
    assert not is_borrowed_gpu_job({"source": "aws", "job_id": "ncp-x"})                    # 출처와 접두사가 다르면 아님


@pytest.mark.parametrize("source, state, tag", [
    ("ncp", "COMPLETED", "ncp_completed"), ("ncp", "FAILED", "ncp_failed"), ("ncp", "CANCELLED", "ncp_cancelled"),
    ("ncp", "RUNNING", "ncp_default"), ("aws", "COMPLETED", "aws_completed"), ("aws", "FAILED", "aws_failed"),
])
def test_borrowed_history_rows_get_their_own_colors(source, state, tag):
    assert history_line_tag({"source": source, "job_id": f"{source}-a", "state": state}) == tag


def test_borrowed_log_header_shows_where_it_ran_exit_code_and_reason():
    job = {"source": "ncp", "job_id": "ncp-a", "node_list": "cur-ncp-a", "exit_code": None, "message": "lost_contact"}
    assert borrowed_exit_summary(job) == "[NCP] 서버 cur-ncp-a · 종료 코드 - · lost_contact"
    assert borrowed_exit_summary({**job, "exit_code": 1, "message": "exit_1"}).endswith("종료 코드 1 · exit_1")
    aws = {"source": "aws", "job_id": "aws-a", "node_list": "aws-g6", "exit_code": 137, "message": "OutOfMemoryError"}
    assert borrowed_exit_summary(aws) == "[AWS] 서버 aws-g6 · 종료 코드 137 · OutOfMemoryError"
