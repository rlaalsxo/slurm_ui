"""서비스 칸·필터(공모전·실습·일반·LAIDD)와 노드 묶음(Slurm 은 노드별, VESSL·NCP·AWS 는 하나씩).

플랜은 컨트롤러가 사용자 번호로 백엔드에 물어 붙인다(사용자의 지금 플랜). 못 붙였으면 서비스를 모른다(`-`)고 보인다.
"""
import pytest

from ui.job_utils import (
    ALL_NODES,
    SERVICE_FILTER_VALUES,
    aggregate_jobs_by_account,
    matches_node,
    matches_service,
    node_filter_values,
    service_label,
)


@pytest.mark.parametrize(("plan", "label"), [
    ("challenge", "CHALLENGE"), ("student", "STUDENT"), (" Student ", "STUDENT"),
    ("free", "GENERAL"), ("pro", "GENERAL"), ("enterprise", "GENERAL"), ("custom", "GENERAL"),
    (None, "-"), ("", "-"),
])
def test_the_service_comes_from_the_users_plan(plan, label):
    assert service_label({"source": "slurm", "account": "481", "plan": plan}) == label


def test_the_service_filter_has_the_three_plan_groups_and_laidd():
    assert SERVICE_FILTER_VALUES == ["All", "Challenge", "Student", "General", "LAIDD"]


def test_each_service_keeps_only_its_jobs_and_unknown_plans_show_only_under_all():
    jobs = [
        {"source": "ncp", "plan": "challenge"},
        {"source": "aws", "plan": "student"},
        {"source": "slurm", "plan": "free"},
        {"source": "slurm", "qos": "laidd", "plan": "challenge"},
        {"source": "slurm"},
    ]

    picked = {value: [i for i, job in enumerate(jobs) if matches_service(job, value)] for value in SERVICE_FILTER_VALUES}

    assert picked == {"All": [0, 1, 2, 3, 4], "Challenge": [0], "Student": [1], "General": [2], "LAIDD": [3]}


HISTORY = [
    {"source": "slurm", "node_list": "connects-11"},
    {"source": "ncp", "node_list": "cur-ncp-07"},
    {"source": "aws", "node_list": "aws-g6"},
    {"source": "slurm", "node_list": "connects-2"},
    {"source": "ncp", "node_list": "cur-ncp-31"},
    {"source": "vessl", "node_list": "vessl-cloud"},
    {"source": "ncp", "node_list": None},   # 서버 없이 끝난 NCP job 도 NCP 로 묶인다
    {"source": "slurm", "node_list": ""},   # 노드 없이 취소된 Slurm job 은 항목을 만들지 않는다
]


def test_the_node_filter_lists_slurm_nodes_one_by_one_and_each_cloud_once():
    assert node_filter_values(HISTORY) == [ALL_NODES, "connects-2", "connects-11", "VESSL", "NCP", "AWS"]
    assert node_filter_values(HISTORY[:2]) == [ALL_NODES, "connects-11", "NCP"]


def test_picking_a_cloud_shows_all_of_its_jobs():
    assert [i for i, job in enumerate(HISTORY) if matches_node(job, "NCP")] == [1, 4, 6]
    assert [i for i, job in enumerate(HISTORY) if matches_node(job, "connects-2")] == [3]
    assert [i for i, job in enumerate(HISTORY) if matches_node(job, "cur-ncp-07")] == []


def test_account_node_usage_groups_cloud_servers_too():
    jobs = [{**job, "account": "481", "email": "a@x.com", "state": "COMPLETED", "job_name": "boltz_1"}
            for job in HISTORY]

    (row,) = aggregate_jobs_by_account(jobs)

    assert {node: info["jobs"] for node, info in row["nodes"].items()} == {
        "connects-11": 1, "connects-2": 1, "NCP": 3, "AWS": 1, "VESSL": 1, "-": 1}


@pytest.fixture
def history_frame(tk_root):
    from ui.jobs_history import JobsHistoryFrame

    frame = JobsHistoryFrame(tk_root)
    yield frame
    frame.destroy()


def _history_job(job_id, source, start, **extra):
    return {"job_id": job_id, "source": source, "state": "COMPLETED", "start": start, "job_name": "boltz_1",
            "account": "481", **extra}


def _shown(frame):
    return [line for line in frame.textbox.get("1.0", "end").splitlines() if line.strip()]


def test_history_tab_shows_source_and_service_and_filters_by_service_and_grouped_node(history_frame):
    history_frame._set_jobs([
        _history_job("ncp-pub-1", "ncp", "2026-12-17T10:00:00", plan="challenge", node_list="cur-ncp-07"),
        _history_job("aws-2-ff", "aws", "2026-12-17T09:00:00", plan="student", node_list="aws-g6"),
        _history_job("51234", "slurm", "2026-12-17T08:00:00", qos="laidd", node_list="connects-2"),
    ])

    lines = _shown(history_frame)
    assert lines[0].split()[:3] == ["Source", "Service", "JobID"]
    assert next(line for line in lines if "ncp-pub-1" in line).split()[:2] == ["NCP", "CHALLENGE"]
    assert next(line for line in lines if "51234" in line).split()[:2] == ["SLURM", "LAIDD"]

    history_frame.service_filter_var.set("Student")
    history_frame.display_history()
    text = "\n".join(_shown(history_frame))
    assert "aws-2-ff" in text and "ncp-pub-1" not in text and "51234" not in text

    history_frame.service_filter_var.set("All")
    history_frame.node_filter_var.set("NCP")
    history_frame.display_history()
    text = "\n".join(_shown(history_frame))
    assert "ncp-pub-1" in text and "aws-2-ff" not in text and "51234" not in text
