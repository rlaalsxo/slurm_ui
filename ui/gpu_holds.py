"""GPU 한 장 빼기 표시 — 컨트롤러 /slurm/gpu-holds·/slurm/node/{노드}/gpus 응답을 화면 문구로 바꾼다."""
STATE_LABELS = {
    "held": "빼 둠",
    "grabbing": "잡는 중",
    "waiting": "기다리는 중",
    "blocked": "막힘",
}
UNLIMITED = "UNLIMITED"


def hold_label(hold):
    state = (hold or {}).get("state")
    return STATE_LABELS.get(state, state or "?")


def format_node_holds(holds):
    """노드 목록 한 줄 끝에 붙일 요약: 'GPU 빼기: 2 빼 둠, 0 기다리는 중'. 없으면 빈 문자열."""
    if not holds:
        return ""
    ordered = sorted(holds, key=lambda hold: hold.get("index", 0))
    return "GPU 빼기: " + ", ".join(f"{hold.get('index')} {hold_label(hold)}" for hold in ordered)


def format_gpu_row(gpu):
    """노드 상세 창의 GPU 한 줄."""
    index = gpu.get("index")
    head = f"GPU {index}  {gpu.get('type') or '-':<10} "
    hold = gpu.get("hold")
    if hold:
        text = f"{hold_label(hold):<6} {hold.get('detail') or ''}"
        if hold.get("state") == "held":
            text += f" — 노드에서 docker run --gpus device={index} 로 사용"
            if hold.get("time_limit") and hold["time_limit"] != UNLIMITED:
                text += f" [시간 제한 {hold['time_limit']} — 곧 무제한으로 바뀜]"
        return head + text
    if gpu.get("used"):
        job_id = gpu.get("job_id")
        return head + (f"사용 중   job {job_id} {gpu.get('job_name') or ''}".rstrip() if job_id
                       else "사용 중   (맡은 job 없음)")
    return head + "비어 있음"


def gpu_choices(view):
    """고를 수 있는 GPU 번호(문자열). 노드에 GPU 가 없으면 빈 목록."""
    return [str(gpu.get("index")) for gpu in (view or {}).get("gpus", [])]
