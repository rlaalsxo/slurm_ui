"""Job History 의 Daily(최근 24시간) 범위와, 색이 같은 줄을 묶어 넣는 빠른 표시가 줄 번호·색을 지키는지."""
import datetime

import pytest

from ui.date_utils import DATETIME_FORMAT, parse_moment, read_date_range, set_last_hours_range
from ui.job_utils import history_line_tag


class FakeEntry:
    def __init__(self, text=""):
        self.text = text

    def delete(self, first, last=None):
        self.text = ""

    def insert(self, index, text):
        self.text = text

    def get(self):
        return self.text


def test_parse_moment_reads_dates_and_minutes():
    assert parse_moment("2026-12-21", is_end=False) == datetime.datetime(2026, 12, 21)
    assert parse_moment("2026-12-21", is_end=True) == datetime.datetime(2026, 12, 22)
    assert parse_moment("2026-12-21 14:36", is_end=True) == datetime.datetime(2026, 12, 21, 14, 36)
    with pytest.raises(ValueError, match="YYYY-MM-DD HH:MM"):
        parse_moment("12/21", is_end=False)


def test_last_hours_range_covers_the_last_day_up_to_the_next_minute():
    start, end = FakeEntry(), FakeEntry()
    set_last_hours_range(start, end, 24, now=datetime.datetime(2026, 12, 22, 14, 35, 20))

    assert (start.text, end.text) == ("2026-12-21 14:36", "2026-12-22 14:36")
    assert read_date_range(start, end) == ("2026-12-21T14:36:00", "2026-12-22T14:36:00")


def test_day_ranges_still_include_the_whole_end_day():
    assert read_date_range(FakeEntry("2026-12-15"), FakeEntry("2026-12-22")) == (
        "2026-12-15T00:00:00", "2026-12-23T00:00:00")


@pytest.fixture
def history_frame(tk_root):
    from ui.jobs_history import JobsHistoryFrame

    frame = JobsHistoryFrame(tk_root)
    yield frame
    frame.destroy()


STATES = ["COMPLETED", "COMPLETED", "FAILED", "CANCELLED", "COMPLETED", "FAILED"]


def _jobs():
    jobs = [{"job_id": f"9{index:04d}", "source": "slurm", "state": STATES[index % len(STATES)],
             "start": f"2026-12-22T10:{59 - index % 60:02d}:{index // 60:02d}", "job_name": "boltz_1",
             "account": "481"} for index in range(120)]
    jobs.append({"job_id": "ncp-pub-1", "source": "ncp", "state": "COMPLETED", "start": "2026-12-22T11:00:00",
                 "job_name": "boltz\nbroken", "account": "481"})
    return jobs


def test_each_mapped_line_shows_its_job_in_its_color(history_frame):
    jobs = _jobs()
    history_frame._set_jobs(jobs)

    assert len(history_frame._job_line_map) == len(jobs)
    for line, job in history_frame._job_line_map.items():
        text = history_frame.textbox.get(f"{line}.0", f"{line}.end")
        assert text.split()[2] == job["job_id"]
        assert history_line_tag(job) in history_frame.textbox.tag_names(f"{line}.0")


def test_daily_button_fills_a_24_hour_window_and_fetches(history_frame, monkeypatch):
    fetched = []
    monkeypatch.setattr(history_frame, "fetch_history", lambda: fetched.append(True))

    history_frame.daily_button.invoke()

    start = datetime.datetime.strptime(history_frame.start_entry.get(), DATETIME_FORMAT)
    end = datetime.datetime.strptime(history_frame.end_entry.get(), DATETIME_FORMAT)
    assert end - start == datetime.timedelta(hours=24) and fetched == [True]
