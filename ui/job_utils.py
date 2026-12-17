import datetime
import re
from collections import defaultdict

from services.laidd import is_laidd_job


ALL_MODELS = "All"
ALL_ACCOUNTS = "All"
ALL_EMAILS = "All"
ALL_NODES = "All"
ALL_SERVICES = "All"
SERVICE_LAIDD = "LAIDD"
SERVICE_CHALLENGE = "Challenge"
SERVICE_STUDENT = "Student"
SERVICE_GENERAL = "General"
SERVICE_FILTER_VALUES = [ALL_SERVICES, SERVICE_CHALLENGE, SERVICE_STUDENT, SERVICE_GENERAL, SERVICE_LAIDD]
# 따로 보는 Curieus 플랜(공모전·실습). 그 밖의 플랜은 모두 General.
_SERVICE_BY_PLAN = {"challenge": SERVICE_CHALLENGE, "student": SERVICE_STUDENT}
# 목록의 SERVICE 칸 폭(가장 긴 값 CHALLENGE).
SERVICE_COLUMN_WIDTH = 9

ALL_STATUSES = "All"
STATUS_COMPLETED = "Completed"
STATUS_FAILED = "Failed"
STATUS_CANCELLED = "Cancelled"
STATUS_OTHER = "Other"  # 실행·대기 중, NODE_FAIL·TIMEOUT 등
STATUS_FILTER_VALUES = [ALL_STATUSES, STATUS_COMPLETED, STATUS_FAILED, STATUS_CANCELLED, STATUS_OTHER]

# 이메일이 들어가므로 번호만 있던 때보다 넓다.
ACCOUNT_COLUMN_WIDTH = 28
# Slurm account 그대로(`481`, `3_admin`, `tools_481`) 보여 주는 칸.
ACCOUNT_ID_COLUMN_WIDTH = 12
ADMIN_ACCOUNT_SUFFIX = "_admin"
TOOLS_ACCOUNT_PREFIX = "tools_"


def safe_text(value, default="-"):
    if value is None or value == "":
        return default
    return str(value)


def cell(value, width, default="-"):
    return f"{safe_text(value, default)[:width]:{width}}"


# 빌린 L4(NCP·AWS). 출처 이름이 곧 job id 접두사(`ncp-`·`aws-`)이고 색 태그 접두사다.
BORROWED_GPU_SOURCES = ("ncp", "aws")
CLOUD_SOURCES = ("vessl",) + BORROWED_GPU_SOURCES
# Curieus 서버가 동시 실행 한도 때문에 아직 컨트롤러에 넘기지 않은 잡(컨트롤러 /slurm/server-queue, ST 칸 QD).
SERVER_QUEUE_SOURCE = "server"
RUNNING_STATES = ("R", "RUNNING")
WAITING_STATES = ("PD", "PENDING")


def source_label(source):
    return {"vessl": "VESSL", "ncp": "NCP", "aws": "AWS", SERVER_QUEUE_SOURCE: "SERVER"}.get(
        safe_text(source, "slurm").lower(), "SLURM")


def borrowed_gpu_source(job):
    """빌린 L4 에서 도는 job 이면 그 출처(ncp·aws), 아니면 None. NCP 의 job 없는 서버 줄(`cur-ncp-…`)은 None."""
    source = safe_text(job.get("source"), "").lower()
    if source in BORROWED_GPU_SOURCES and safe_text(job.get("job_id"), "").startswith(f"{source}-"):
        return source
    return None


def is_borrowed_gpu_job(job):
    """실행 중 로그를 컨트롤러에서 바로 볼 수 있는 job(NCP·AWS)."""
    return borrowed_gpu_source(job) is not None


def is_server_queued(job):
    return safe_text(job.get("source"), "").lower() == SERVER_QUEUE_SOURCE


def live_queue_summary(jobs, server_queue):
    """Live 탭 맨 위 한 줄: 남은 잡 = 실행 + Slurm 대기 + 클라우드 대기 + 서버 대기. server_queue 가 None 이면 못 읽은 것.

    NCP 의 job 없는 서버 줄은 상태가 IDLE·BOOT·STOP 이라 어느 쪽에도 세지 않는다.
    """
    states = [(safe_text(job.get("source"), "slurm").lower(), normalized_state(job.get("state"))) for job in jobs]
    running = sum(state in RUNNING_STATES for _, state in states)
    cloud_waiting = sum(source in CLOUD_SOURCES and state in WAITING_STATES for source, state in states)
    slurm_waiting = sum(source not in CLOUD_SOURCES and state in WAITING_STATES for source, state in states)
    known = running + slurm_waiting + cloud_waiting
    parts = f"실행 {running} + Slurm 대기 {slurm_waiting} + 클라우드 대기 {cloud_waiting}"
    if server_queue is None:
        return f"남은 잡 {known} 이상 = {parts} + 서버 대기 ? (조회 실패)"
    total = server_queue["total"]
    waits = [row["wait_seconds"] for row in server_queue["jobs"] if isinstance(row.get("wait_seconds"), int)]
    oldest = f" (가장 오래 기다린 것 {format_seconds(max(waits))})" if waits else ""
    return f"남은 잡 {known + total} = {parts} + 서버 대기 {total}{oldest}"


def borrowed_live_tag(source, state):
    """NCP·AWS 줄 색: job 실행·대기, NCP 의 job 없는 서버(IDLE 쉬는 중, BOOT 부팅 중, STOP 반납 중)."""
    return {"R": f"{source}_running", "RUNNING": f"{source}_running", "PD": f"{source}_pending",
            "PENDING": f"{source}_pending", "IDLE": f"{source}_idle", "BOOT": f"{source}_pending",
            "STOP": "default"}.get(normalized_state(state), "default")


def borrowed_exit_summary(job):
    """NCP·AWS 이력 로그 창 맨 위 한 줄. 로그가 올라가기 전에 서버 쪽에서 끝난 job 은 이 이유가 유일한 단서다."""
    code = job.get("exit_code")
    message = safe_text(job.get("message"), "")
    return (f"[{source_label(job.get('source'))}] 서버 {safe_text(job.get('node_list'))} · "
            f"종료 코드 {'-' if code is None else code}") + (f" · {message}" if message else "")


def job_service(job):
    """LAIDD 잡은 LAIDD, Curieus 잡은 컨트롤러가 붙인 사용자 플랜으로 Challenge·Student·General. 플랜을 모르면 None."""
    if is_laidd_job(job):
        return SERVICE_LAIDD
    plan = safe_text(job.get("plan"), "").strip().lower()
    if not plan:
        return None
    return _SERVICE_BY_PLAN.get(plan, SERVICE_GENERAL)


def service_label(job):
    """SERVICE 칸. 플랜을 모르면(조회 실패·옛 컨트롤러·job 없는 NCP 서버 줄) `-`."""
    service = job_service(job)
    return service.upper() if service else "-"


def matches_service(job, selected):
    """서비스 필터. 플랜을 모르는 job 은 All 에서만 보인다."""
    return selected == ALL_SERVICES or job_service(job) == selected


def account_display(job):
    """account 칸에 보일 값. 컨트롤러가 붙인 `email` 이 있으면 이메일, 없으면(LAIDD·조회 실패) Slurm account."""
    account = safe_text(job.get("account"), "unknown")
    email = safe_text(job.get("email"), "")
    if not email:
        return account
    if account.endswith(ADMIN_ACCOUNT_SUFFIX):
        return f"{email} (admin)"
    if account.startswith(TOOLS_ACCOUNT_PREFIX):
        return f"{email} (tools)"
    return email


def account_id(job):
    """Slurm account 그대로 — 이메일 옆 번호 칸."""
    return safe_text(job.get("account"), "unknown")


def account_email(job):
    """이메일 칸. 번호 칸이 따로 있어 관리자·도구 표시는 붙이지 않는다. 없으면 `-`."""
    return safe_text(job.get("email"))


def _account_id_sort_key(account):
    """숫자 계정은 숫자 순(2 < 10)으로 먼저, `3_admin`·`tools_481` 같은 나머지는 글자 순으로 뒤에."""
    return (0, int(account), "") if account.isdigit() else (1, 0, account)


def account_filter_values(jobs):
    return [ALL_ACCOUNTS] + sorted({account_id(job) for job in jobs}, key=_account_id_sort_key)


def email_filter_values(jobs):
    """이메일이 없는 job(LAIDD·조회 실패)은 이메일 필터에 항목을 만들지 않는다."""
    return [ALL_EMAILS] + sorted({job["email"] for job in jobs if safe_text(job.get("email"), "")})


def _natural_sort_key(text):
    """`connects-2` 가 `connects-11` 앞에 오도록 숫자 부분은 숫자로 비교한다."""
    return [(0, int(part), "") if part.isdigit() else (1, 0, part) for part in re.split(r"(\d+)", text)]


def node_group(job):
    """Node 필터·노드별 사용량의 이름. Slurm 은 노드 이름 그대로, 클라우드(VESSL·NCP·AWS)는 출처 하나로 묶는다. 노드가 없으면 ''."""
    source = safe_text(job.get("source"), "slurm").lower()
    if source in CLOUD_SOURCES:
        return source_label(source)
    return safe_text(job.get("node_list"), "")


def node_filter_values(jobs):
    """Slurm 노드는 이름 순으로, 그 뒤에 있는 클라우드 묶음만 VESSL·NCP·AWS 순으로. 노드가 없는 job(대기 중 취소 등)은 항목을 만들지 않는다."""
    groups = {node_group(job) for job in jobs} - {""}
    clouds = [source_label(source) for source in CLOUD_SOURCES]
    slurm_nodes = sorted(groups - set(clouds), key=_natural_sort_key)
    return [ALL_NODES] + slurm_nodes + [cloud for cloud in clouds if cloud in groups]


def matches_node(job, selected):
    return selected == ALL_NODES or node_group(job) == selected


def matches_account(job, selected):
    return selected == ALL_ACCOUNTS or account_id(job) == selected


def matches_email(job, selected):
    return selected == ALL_EMAILS or safe_text(job.get("email"), "") == selected


def status_category(state):
    if is_completed(state):
        return STATUS_COMPLETED
    if is_failed(state):
        return STATUS_FAILED
    if is_cancelled(state):
        return STATUS_CANCELLED
    return STATUS_OTHER


def matches_status(job, selected):
    return selected == ALL_STATUSES or status_category(job.get("state")) == selected


def history_line_tag(job):
    """job 이력 한 줄의 색 태그. LAIDD → VESSL → SLURM 순으로 색 계열을 고르고 상태로 밝기를 나눈다."""
    status = status_category(job.get("state"))
    if is_laidd_job(job):
        prefix = "laidd_"
    elif safe_text(job.get("source"), "slurm").lower() == "vessl":
        prefix = "vessl_"
    elif safe_text(job.get("source"), "slurm").lower() in BORROWED_GPU_SOURCES:
        prefix = f"{safe_text(job.get('source')).lower()}_"
    else:
        prefix = ""
    suffix = {
        STATUS_COMPLETED: "completed",
        STATUS_FAILED: "failed",
        STATUS_CANCELLED: "cancelled",
    }.get(status, "default")
    if prefix == "vessl_" and suffix == "cancelled":
        suffix = "default"  # 기존 VESSL 색 계열에는 취소 색이 없다
    return prefix + suffix


def normalized_state(state):
    return safe_text(state, "").upper().strip()


def is_completed(state):
    return normalized_state(state) in ("COMPLETED", "CD")


def is_failed(state):
    return normalized_state(state) in ("FAILED", "F")


def is_cancelled(state):
    state = normalized_state(state)
    return state.startswith("CANCELLED") or state == "CA"


def extract_model(job_name):
    name = safe_text(job_name, "unknown")
    if "_" not in name:
        return name
    return name.rsplit("_", 1)[0] or "unknown"


def model_key(job_name):
    """모델명 추출. 기본은 백엔드 /job-stats와 동일하게 첫 세그먼트(_/- 기준, 소문자).

    단, dynoGen 작업은 변이별로 나눈다. dynoGen 잡 이름은
    `dynogen_<variant>_<job_id>` 형태이고 job_id는 UUID(언더스코어 없음)라,
    마지막 `_<job_id>`만 떼면 `dynogen_<variant>` 전체 변이가 복원된다.
    변이 목록을 하드코딩하지 않으므로 신규 변이도 자동 대응된다.

    batch/extern 같은 SLURM 내부 스텝은 통계에서 제외되므로 None을 반환한다.
    (routers/slurm_statistics.py 참조)
    """
    name = safe_text(job_name, "")
    if not name or name in ("batch", "extern"):
        return None
    first = re.split(r"[_\-]", name)[0].lower()
    if first == "dynogen":
        return name.rsplit("_", 1)[0].lower()
    return first


def job_elapsed_seconds(job):
    """Job 실행시간(초). 백엔드가 주는 elapsed_raw를 우선 사용하고,
    없거나 파싱 실패 시 start/end로 계산해 폴백한다."""
    try:
        seconds = int(job.get("elapsed_raw"))
        if seconds > 0:
            return seconds
    except (TypeError, ValueError):
        pass
    return int(parse_duration_seconds(job.get("start"), job.get("end")))


def parse_duration_seconds(start_str, end_str):
    start_str = safe_text(start_str, "")
    end_str = safe_text(end_str, "")
    if not start_str or not end_str or start_str == "-" or end_str == "-":
        return 0

    for fmt in ("%Y-%m-%dT%H:%M:%S", "%Y-%m-%d %H:%M:%S"):
        try:
            start = datetime.datetime.strptime(start_str[:19], fmt)
            end = datetime.datetime.strptime(end_str[:19], fmt)
            return max(0, (end - start).total_seconds())
        except ValueError:
            continue
    return 0


def format_seconds(seconds):
    seconds = int(seconds)
    if seconds <= 0:
        return "0:00:00"

    days = seconds // 86400
    hours = (seconds % 86400) // 3600
    minutes = (seconds % 3600) // 60
    secs = seconds % 60
    if days > 0:
        return f"{days}d {hours:02d}:{minutes:02d}:{secs:02d}"
    return f"{hours}:{minutes:02d}:{secs:02d}"


def hms_to_seconds(value):
    try:
        hours, minutes, seconds = map(int, safe_text(value, "0:00:00").split(":"))
        return hours * 3600 + minutes * 60 + seconds
    except (TypeError, ValueError):
        return 0


def success_tag(completed, total):
    rate = completed / total if total else 0
    if rate > 0.9:
        return "good"
    if rate > 0.6:
        return "warn"
    return "bad"


def aggregate_jobs_by_account(jobs):
    accounts = defaultdict(lambda: {
        "total": 0,
        "completed": 0,
        "failed": 0,
        "cancelled": 0,
        "total_seconds": 0,
        "models": defaultdict(int),
        "nodes": defaultdict(lambda: {"jobs": 0, "seconds": 0}),
    })

    for job in jobs:
        account = account_display(job)
        state = job.get("state")
        data = accounts[account]
        data["account_id"] = account_id(job)

        data["total"] += 1
        if is_completed(state):
            data["completed"] += 1
        elif is_failed(state):
            data["failed"] += 1
        elif is_cancelled(state):
            data["cancelled"] += 1

        duration = parse_duration_seconds(job.get("start"), job.get("end"))
        data["total_seconds"] += duration
        data["models"][extract_model(job.get("job_name"))] += 1

        node = node_group(job) or "-"
        data["nodes"][node]["jobs"] += 1
        data["nodes"][node]["seconds"] += duration

    return [
        {
            "account": name,
            "account_id": data["account_id"],
            "total": data["total"],
            "completed": data["completed"],
            "failed": data["failed"],
            "cancelled": data["cancelled"],
            "total_seconds": data["total_seconds"],
            "models": dict(data["models"]),
            "nodes": {node: dict(info) for node, info in data["nodes"].items()},
        }
        for name, data in accounts.items()
    ]


def aggregate_model_accounts(jobs, model):
    """특정 모델(백엔드 모델명 기준)에 속한 Job들을 account별로 집계한다.

    (SLURM 잡의 user는 대부분 root라 의미가 없어 account로 그룹핑한다.)
    min/max/avg 실행시간은 모두 '완료(COMPLETED)' Job 기준으로 계산한다
    (실행시간이 의미 있는 집합으로 통일; 완료 0건이면 0).
    """
    accounts = defaultdict(lambda: {
        "total": 0,
        "completed": 0,
        "failed": 0,
        "cancelled": 0,
        "completed_seconds": [],
    })

    for job in jobs:
        if model_key(job.get("job_name")) != model:
            continue

        account = account_display(job)
        state = job.get("state")
        data = accounts[account]
        data["account_id"] = account_id(job)

        data["total"] += 1
        if is_completed(state):
            data["completed"] += 1
            seconds = job_elapsed_seconds(job)
            if seconds > 0:
                data["completed_seconds"].append(seconds)
        elif is_failed(state):
            data["failed"] += 1
        elif is_cancelled(state):
            data["cancelled"] += 1

    result = []
    for account, data in accounts.items():
        times = data["completed_seconds"]
        result.append({
            "account": account,
            "account_id": data["account_id"],
            "total": data["total"],
            "completed": data["completed"],
            "failed": data["failed"],
            "cancelled": data["cancelled"],
            "avg_sec": (sum(times) / len(times)) if times else 0,
            "min_sec": min(times) if times else 0,
            "max_sec": max(times) if times else 0,
        })
    return result


def aggregate_model_stats(jobs):
    """raw jobs를 모델별로 집계한다.

    model_key로 그룹핑하되 dynoGen은 변이별로 나뉜다.
    avg/min/max 실행시간은 모두 '완료(COMPLETED)' Job만 대상으로 계산한다
    (실패/취소 Job은 시간 통계에서 제외; 완료 0건이면 0).
    시간은 초 단위로 반환한다. (account 드릴다운 aggregate_model_accounts와 동일 기준)
    """
    stats = defaultdict(lambda: {
        "total": 0,
        "completed": 0,
        "failed": 0,
        "cancelled": 0,
        "completed_times": [],
    })

    for job in jobs:
        model = model_key(job.get("job_name"))
        if model is None:
            continue

        state = job.get("state")
        data = stats[model]

        data["total"] += 1
        if is_completed(state):
            data["completed"] += 1
            seconds = job_elapsed_seconds(job)
            if seconds > 0:
                data["completed_times"].append(seconds)
        elif is_failed(state):
            data["failed"] += 1
        elif is_cancelled(state):
            data["cancelled"] += 1

    result = []
    for model, data in stats.items():
        times = data["completed_times"]
        result.append({
            "model": model,
            "total": data["total"],
            "completed": data["completed"],
            "failed": data["failed"],
            "cancelled": data["cancelled"],
            "avg_sec": (sum(times) / len(times)) if times else 0,
            "min_sec": min(times) if times else 0,
            "max_sec": max(times) if times else 0,
        })
    return result
