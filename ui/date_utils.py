import datetime

DATE_FORMAT = "%Y-%m-%d"
DATETIME_FORMAT = "%Y-%m-%d %H:%M"


def set_recent_range(start_entry, end_entry, days):
    end = datetime.date.today()
    start = end - datetime.timedelta(days=days)
    set_date_range(start_entry, end_entry, start, end)


def set_last_hours_range(start_entry, end_entry, hours, now=None):
    """지금부터 hours 시간 전까지를 분 단위로 채운다. 끝은 다음 분으로 올려 방금 시작한 잡도 들어오게 한다."""
    now = now or datetime.datetime.now()
    end = now.replace(second=0, microsecond=0) + datetime.timedelta(minutes=1)
    start = end - datetime.timedelta(hours=hours)
    _fill(start_entry, start.strftime(DATETIME_FORMAT))
    _fill(end_entry, end.strftime(DATETIME_FORMAT))


def set_all_range(start_entry, end_entry):
    set_date_range(start_entry, end_entry, datetime.date(2000, 1, 1), datetime.date.today())


def set_date_range(start_entry, end_entry, start, end):
    _fill(start_entry, start.isoformat())
    _fill(end_entry, end.isoformat())


def _fill(entry, text):
    entry.delete(0, "end")
    entry.insert(0, text)


def parse_moment(text, is_end):
    """'YYYY-MM-DD HH:MM' 는 그 시각, 'YYYY-MM-DD' 는 그날 0시(끝이면 다음 날 0시 — 그날 전체)."""
    try:
        return datetime.datetime.strptime(text, DATETIME_FORMAT)
    except ValueError:
        pass
    try:
        day = datetime.datetime.strptime(text, DATE_FORMAT)
    except ValueError:
        raise ValueError(f"Invalid date: {text!r} (use YYYY-MM-DD or YYYY-MM-DD HH:MM)") from None
    return day + datetime.timedelta(days=1) if is_end else day


def read_date_range(start_entry, end_entry):
    start_str = start_entry.get().strip()
    end_str = end_entry.get().strip()
    if not start_str or not end_str:
        raise ValueError("Please enter both start and end dates.")

    start = parse_moment(start_str, is_end=False)
    end = parse_moment(end_str, is_end=True)
    return start.isoformat(), end.isoformat()
