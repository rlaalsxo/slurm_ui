import requests
import datetime
import os
import sys
from typing import NamedTuple, Optional
from dotenv import load_dotenv

from services.laidd import is_laidd_job

# ==========================
# 환경 설정 로드 (PyInstaller 대응)
# ==========================
def get_base_dir():
    if getattr(sys, 'frozen', False):
        # PyInstaller로 빌드된 실행파일이면 _MEIPASS 사용
        return sys._MEIPASS
    # 개발 중일 때는 현재 파일 기준으로 경로 계산
    return os.path.dirname(os.path.abspath(__file__))


BASE_DIR = get_base_dir()
ENV_PATH = os.path.join(BASE_DIR, ".env")

# .env 로드
load_dotenv(ENV_PATH)

# ==========================
# 환경변수 읽기
# ==========================
URL_MAIN = os.getenv("SLURM_CONTROLLER_URL_MAIN", "http://127.0.0.1:8000")
URL_TEST = os.getenv("SLURM_CONTROLLER_URL_TEST", "http://127.0.0.1:8001")
# 컨트롤러 호출자 토큰(컨트롤러 CONTROLLER_API_TOKEN 과 같은 값). .env 의 SLURM_CONTROLLER_TOKEN.
CONTROLLER_TOKEN = os.getenv("SLURM_CONTROLLER_TOKEN") or None
VERIFY_PRESIGNED_URL = os.getenv("VERIFY_PRESIGNED_URL", "false").lower() in ("1", "true", "yes")

# job 이력 조회 타임아웃(초). 다른 호출(nodes/queue 5초, job-stats 15초)보다 긴 이유는
# 조회 범위를 사용자가 정하고("All" = 365일) 응답이 페이지 없이 한 번에 오기 때문이다.
JOB_HISTORY_TIMEOUT_SECONDS = int(os.getenv("JOB_HISTORY_TIMEOUT_SECONDS", "60"))

# Curieus 서버 URL (로그 조회용)
SERVER_URL_MAIN = os.getenv("SERVER_URL_MAIN", "")
SERVER_URL_TEST = os.getenv("SERVER_URL_TEST", "")
_session = requests.Session()

_current_env = "MAIN"  # 기본값: MAIN


# ==========================
# 유틸 함수
# ==========================
def set_env(env: str):
    """Slurm 환경 변경 (MAIN / TEST)"""
    global _current_env
    env = env.upper().strip()
    if env not in ("MAIN", "TEST"):
        raise ValueError("env must be 'MAIN' or 'TEST'")
    _current_env = env


def get_base_url():
    """현재 환경에 따른 BASE_URL 반환"""
    return URL_TEST if _current_env == "TEST" else URL_MAIN


def get_current_env():
    return _current_env


def get_server_url():
    """현재 환경에 따른 Curieus 서버 URL 반환 (로그 조회용)"""
    return SERVER_URL_TEST if _current_env == "TEST" else SERVER_URL_MAIN


def _request_json(method, url, timeout=10, **kwargs):
    res = _session.request(method, url, timeout=timeout, **kwargs)
    res.raise_for_status()
    return res.json()


def _slurm_request(method, path, **kwargs):
    """컨트롤러 호출 — 컨트롤러가 CONTROLLER_API_TOKEN 을 켜면 X-Controller-Token 이 필요하다."""
    headers = dict(kwargs.pop("headers", None) or {})
    if CONTROLLER_TOKEN:
        headers["X-Controller-Token"] = CONTROLLER_TOKEN
    return _request_json(method, f"{get_base_url()}{path}", headers=headers, **kwargs)


def _origin(url):
    from urllib.parse import urlsplit
    parsed = urlsplit(url)
    return parsed.scheme.lower(), (parsed.hostname or "").lower(), parsed.port


def _is_controller_url(url):
    """SERVER_URL 이 컨트롤러 자신을 가리키는지(컨트롤러가 /slurm/logs 를 서버로 넘겨 준다)."""
    return _origin(url) == _origin(get_base_url())


# ==========================
# API 함수들
# ==========================
def get_nodes():
    return _slurm_request("GET", "/slurm/nodes", timeout=5)


def _require_plain_http_url(url, purpose):
    """키를 실어 보낼 주소의 모양을 확인한다 — 사용자 정보·쿼리·조각이 붙은 주소는 거절한다."""
    from urllib.parse import urlsplit
    parsed = urlsplit(url)
    if parsed.scheme not in ("http", "https") or not parsed.hostname or parsed.username or parsed.password or parsed.query or parsed.fragment:
        raise ValueError(f"{purpose} requires a valid configured HTTP or HTTPS server URL")


def _telemetry_get(path, **params):
    suffix = get_current_env()
    url = os.getenv(f"LOG_MANAGER_URL_{suffix}", "").rstrip("/")
    key = os.getenv(f"LOG_MANAGER_READ_KEY_{suffix}", "")
    if not url or not key:
        raise ValueError("Configure LOG_MANAGER_URL_MAIN/TEST and LOG_MANAGER_READ_KEY_MAIN/TEST")
    _require_plain_http_url(url, "Diagnostics")
    return _request_json("GET", url+path, params={"environment": suffix, **params},
                         headers={"X-API-Key": key}, timeout=10, allow_redirects=False)


def get_nodes_with_telemetry():
    nodes = get_nodes()
    try:
        samples = _telemetry_get("/telemetry/nodes")["nodes"]
        by_node = {}
        for sample in samples:
            existing = by_node.get(sample["node"])
            if existing is None or sample["source"] == "host":
                by_node[sample["node"]] = sample
        for node in nodes:
            sample = by_node.get(node["name"])
            if not sample:
                node["diagnostics"] = "No samples"
                continue
            temperatures, warnings = [], []
            for device in sample.get("devices", []):
                metrics = device.get("metrics", {})
                temp = metrics.get("temperature_c")
                if temp is not None:
                    temperatures.append(f"{device['uuid']}={temp:.1f}C")
                limit = metrics.get("temperature_limit_c")
                if metrics.get("thermal_throttle") or (temp is not None and limit is not None and temp >= limit):
                    warnings.append("THERMAL WARNING")
            node["diagnostics"] = ("STALE " if sample["stale"] else "") + ", ".join(temperatures + warnings)
            node["last_sample"] = sample["timestamp"]
    except (requests.RequestException, ValueError, KeyError):
        for node in nodes:
            node["diagnostics"] = "Diagnostics unavailable"
    return nodes


def get_job_diagnostics(job):
    from urllib.parse import quote
    job_id = job.get("internal_job_id") or job.get("job_id")
    return _telemetry_get(f"/telemetry/jobs/{quote(str(job_id), safe='')}/attempts", executor_job_id=str(job.get("job_id")))


def get_queue():
    return _slurm_request("GET", "/slurm/queue", timeout=5)


# 컨트롤러가 백엔드에 한 번 더 묻고(5초) 이메일도 붙여(5초) 주므로 /slurm/queue 보다 길게 기다린다.
SERVER_QUEUE_TIMEOUT_SECONDS = 15


def get_server_queue():
    """Curieus 서버가 동시 실행 한도 때문에 아직 컨트롤러에 넘기지 않은 잡: `{"total": 전체 건수, "jobs": [줄]}`."""
    body = _slurm_request("GET", "/slurm/server-queue", timeout=SERVER_QUEUE_TIMEOUT_SECONDS)
    if not isinstance(body, dict) or not isinstance(body.get("total"), int) or not isinstance(body.get("jobs"), list):
        raise ValueError("unexpected /slurm/server-queue response")
    return body


class LiveQueue(NamedTuple):
    jobs: list
    server_queue: Optional[dict]  # None 이면 서버 대기를 못 읽었다(이유는 server_error)
    server_error: Optional[str]


def _failure_reason(exc):
    """컨트롤러가 준 이유(`message` 또는 FastAPI 의 `detail`)가 있으면 그것을, 없으면 예외 문구를."""
    response = getattr(exc, "response", None)
    try:
        body = response.json() if response is not None else None
    except ValueError:
        body = None
    message = (body.get("message") or body.get("detail")) if isinstance(body, dict) else None
    return str(message) if message else str(exc)


def get_live_queue():
    """Live 탭 데이터. 컨트롤러 대기열을 못 받으면 예외, 서버 대기는 덤이라 못 받아도 대기열은 그대로 돌려준다."""
    jobs = get_queue()
    try:
        return LiveQueue(jobs, get_server_queue(), None)
    except (requests.RequestException, ValueError) as exc:
        return LiveQueue(jobs, None, _failure_reason(exc))


def get_jobs(start=None, end=None):
    if not start or not end:
        now = datetime.datetime.now()
        start = (now - datetime.timedelta(days=7)).isoformat()
        end = now.isoformat()

    return _slurm_request(
        "GET",
        "/slurm/jobs",
        params={"start": start, "end": end},
        # 조회 범위를 사용자가 정하므로("All" = 365일) 이 호출이 가장 무겁다. 응답은
        # 페이지 없이 통째로 오기 때문에 넓은 범위에서는 10초로 부족했다(실측: 타임아웃).
        # connect/read 공용 값이라 서버가 죽어 있을 때 그만큼 더 기다리는 건 감수한다.
        timeout=JOB_HISTORY_TIMEOUT_SECONDS,
    )


def get_job_status(job_id):
    return _slurm_request("GET", f"/slurm/status/{job_id}", timeout=5)

def get_job_stats(start=None, end=None):
    """모델별 Job 통계 조회"""
    if not start or not end:
        now = datetime.datetime.now()
        start = (now - datetime.timedelta(days=30)).isoformat()
        end = now.isoformat()

    return _slurm_request(
        "GET",
        "/slurm/job-stats",
        params={"start": start, "end": end},
        timeout=15,
    )


def _laidd_log_endpoint():
    """LAIDD 서버 주소와 읽기 전용 토큰. 둘 중 하나라도 비어 있으면 설정 오류다."""
    suffix = get_current_env()
    url = os.getenv(f"SERVER_URL_LAIDD_{suffix}", "").rstrip("/")
    token = os.getenv(f"LAIDD_LOG_TOKEN_{suffix}", "")
    if not url or not token:
        raise ValueError("Configure SERVER_URL_LAIDD_MAIN/TEST and LAIDD_LOG_TOKEN_MAIN/TEST in .env")
    _require_plain_http_url(url, "LAIDD log lookup")
    return url, token


def _log_lookup(job_id, job):
    """로그 조회 응답 `{"url": presigned, "content"?: 본문}`. LAIDD 잡은 LAIDD 서버에, 나머지는 Curieus 쪽에 묻는다.

    두 서버가 같은 계약(`GET /slurm/logs/{executor_job_id}`)을 쓴다. 컨트롤러는 암호화 로그용 본문(`content`)도 준다.
    LAIDD 쪽은 사용자 세션이 없는 도구라 `X-API-Key` 로 인증하고, 키가 리다이렉트로 새지 않게 따라가지 않는다.
    """
    if is_laidd_job(job):
        url, token = _laidd_log_endpoint()
        return _request_json(
            "GET",
            f"{url}/slurm/logs/{job_id}",
            params={"job_id": job.get("internal_job_id")} if job.get("internal_job_id") else {},
            headers={"X-API-Key": token},
            timeout=10,
            allow_redirects=False,
        )

    url = get_server_url()
    if not url:
        raise ValueError("SERVER_URL not configured in .env")
    params = {}
    if job:
        params = {
            "user_id": job.get("user_id") or job.get("account"),
            "job_id": job.get("internal_job_id"),
            "model_id": job.get("model_id"),
        }
        params = {key: value for key, value in params.items() if value not in (None, "")}
    # SERVER_URL 이 컨트롤러면 토큰이 있어야 401 이 안 난다. 다른 서버로는 토큰을 보내지 않고, 리다이렉트로도 새지 않게 한다.
    token_kwargs = {}
    if CONTROLLER_TOKEN and _is_controller_url(url):
        token_kwargs = {"headers": {"X-Controller-Token": CONTROLLER_TOKEN}, "allow_redirects": False}
    return _request_json(
        "GET",
        f"{url}/slurm/logs/{job_id}",
        params=params,
        timeout=10,
        **token_kwargs,
    )


def get_job_log(job_id, job=None):
    """SLURM Job 로그. 본문이 오면 그걸 쓰고(암호화 로그는 presigned 링크로 열리지 않는다), 없으면 링크로 받는다."""
    found = _log_lookup(job_id, job)
    if found.get("content") is not None:
        return found["content"]
    log_res = _session.get(found["url"], timeout=30, verify=VERIFY_PRESIGNED_URL)
    log_res.raise_for_status()
    return log_res.text


def get_node_detail(node_name):
    return _slurm_request("GET", f"/slurm/node/{node_name}", timeout=5)


def drain_node(node_name):
    return _slurm_request("POST", f"/slurm/node/{node_name}/drain", timeout=10)


def resume_node(node_name):
    return _slurm_request("POST", f"/slurm/node/{node_name}/resume", timeout=10)


# ---- GPU 한 장 빼기: 노드는 그대로 두고 고른 번호의 GPU 만 Slurm 배정에서 뺀다 ----
def get_gpu_holds():
    return _slurm_request("GET", "/slurm/gpu-holds", timeout=10)["holds"]


def get_nodes_with_gpu_holds():
    """노드 목록 + 진단 + 빼 둔 GPU. 컨트롤러가 이 기능 전이거나 조회가 실패하면 빼기 칸만 비운다."""
    nodes = get_nodes_with_telemetry()
    try:
        holds = get_gpu_holds()
    except (requests.RequestException, KeyError, TypeError, ValueError):
        holds = []
    for node in nodes:
        node["gpu_holds"] = [hold for hold in holds if hold.get("node") == node.get("name")]
    return nodes


def get_node_gpus(node_name):
    return _slurm_request("GET", f"/slurm/node/{node_name}/gpus", timeout=15)


def _gpu_action(node_name, index, action, timeout):
    try:
        return _slurm_request("POST", f"/slurm/node/{node_name}/gpu/{int(index)}/{action}", timeout=timeout)
    except requests.HTTPError as exc:   # 컨트롤러가 준 이유(번호 없음·제출 실패)를 그대로 보여 준다
        raise RuntimeError(_failure_reason(exc)) from exc


def hold_gpu(node_name, index):
    # 처음 한 번은 컨트롤러가 gpuhold 계정 등록(sacctmgr)까지 해서 오래 걸릴 수 있다.
    return _gpu_action(node_name, index, "hold", timeout=60)


def release_gpu(node_name, index):
    return _gpu_action(node_name, index, "release", timeout=30)

