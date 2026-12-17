import customtkinter as ctk

from services.api_client import get_job_log, get_live_queue
from ui.background import BackgroundTaskMixin, run_detached
from services.laidd import is_laidd_job
from ui.job_utils import (
    ACCOUNT_COLUMN_WIDTH,
    ACCOUNT_ID_COLUMN_WIDTH,
    SERVICE_COLUMN_WIDTH,
    account_email,
    account_id,
    cell,
    borrowed_live_tag,
    is_borrowed_gpu_job,
    is_server_queued,
    live_queue_summary,
    normalized_state,
    safe_text,
    service_label,
    source_label,
)


class JobsLiveFrame(BackgroundTaskMixin, ctk.CTkFrame):
    def __init__(self, master):
        super().__init__(master)
        self._init_background_tasks()
        self._refreshing = False
        self._auto_after_id = None
        self._auto_interval = 60000

        top_frame = ctk.CTkFrame(self)
        top_frame.pack(fill="x", padx=10, pady=(10, 5))

        self.title_label = ctk.CTkLabel(
            top_frame,
            text="Slurm Queue (Live Job Monitor)",
            font=ctk.CTkFont(size=16, weight="bold"),
        )
        self.title_label.pack(side="left", padx=5)

        self.refresh_button = ctk.CTkButton(
            top_frame,
            text="Refresh Now",
            width=150,
            command=self.on_manual_refresh,
        )
        self.refresh_button.pack(side="right", padx=5)

        self.textbox = ctk.CTkTextbox(
            self,
            font=ctk.CTkFont(family="Consolas", size=13),
        )
        self.textbox.pack(fill="both", expand=True, padx=10, pady=10)

        self.textbox.tag_config("running", foreground="#00ff66")
        self.textbox.tag_config("pending", foreground="#ffcc00")
        self.textbox.tag_config("error", foreground="#ff3333")
        self.textbox.tag_config("default", foreground="#cccccc")
        self.textbox.tag_config("vessl_running", foreground="#bb86fc")
        self.textbox.tag_config("vessl_pending", foreground="#9966cc")
        self.textbox.tag_config("laidd_running", foreground="#4dd0e1")
        self.textbox.tag_config("laidd_pending", foreground="#80cbc4")
        self.textbox.tag_config("laidd_default", foreground="#80cbc4")
        self.textbox.tag_config("ncp_running", foreground="#ff9e40")
        self.textbox.tag_config("ncp_pending", foreground="#ffcc80")
        self.textbox.tag_config("ncp_idle", foreground="#8d6e63")
        self.textbox.tag_config("aws_running", foreground="#f06292")
        self.textbox.tag_config("aws_pending", foreground="#f8bbd0")
        self.textbox.tag_config("server_queued", foreground="#9e9e9e")
        self.textbox.tag_config("summary", foreground="#ffffff")

        self.fetch_and_render()
        self.start_auto_refresh()

    def on_manual_refresh(self):
        if not self._refreshing:
            self.fetch_and_render()

    def start_auto_refresh(self):
        if self._auto_after_id is None:
            self._auto_after_id = self.after(self._auto_interval, self._auto_tick)

    def stop_auto_refresh(self):
        if self._auto_after_id is None:
            return
        try:
            self.after_cancel(self._auto_after_id)
        except Exception:
            pass
        finally:
            self._auto_after_id = None

    def _auto_tick(self):
        if not self._refreshing:
            self.fetch_and_render()
        self._auto_after_id = self.after(self._auto_interval, self._auto_tick)

    def fetch_and_render(self):
        self.run_background(
            task=get_live_queue,
            on_start=self._begin_refresh,
            on_success=self.display_jobs,
            on_error=lambda exc: self._show_error(f"Error fetching queue: {exc}"),
            on_done=self._finish_refresh,
        )

    def display_jobs(self, live):
        """컨트롤러 대기열을 상태 순으로, 그 아래 서버 대기(꺼내는 순서)를 붙인다. 맨 위는 남은 잡 요약."""
        jobs = sorted(live.jobs, key=self._state_priority)
        server_rows = live.server_queue["jobs"] if live.server_queue else []
        self._diagnostic_jobs = {}
        self.textbox.bind("<Button-3>", self._show_diagnostics)
        self.textbox.bind("<Double-Button-1>", self._show_borrowed_gpu_log)

        self.textbox.delete("1.0", "end")
        self.textbox.insert("end", live_queue_summary(live.jobs, live.server_queue) + "\n", "summary")
        if live.server_error:
            self.textbox.insert("end", f"서버 대기열 조회 실패: {live.server_error}\n", "error")
        header = (
            f"{'SOURCE':8} {'SERVICE':{SERVICE_COLUMN_WIDTH}} {'JOBID':8} {'PARTITION':14} {'NAME':20} {'USER':12} "
            f"{'ACCOUNT':{ACCOUNT_ID_COLUMN_WIDTH}} {'EMAIL':{ACCOUNT_COLUMN_WIDTH}} {'ST':4} {'TIME':8} {'NODES':6} "
            "NODELIST(REASON)\n"
        )
        self.textbox.insert("end", header, "default")
        separator_width = 131 + SERVICE_COLUMN_WIDTH + 1 + ACCOUNT_ID_COLUMN_WIDTH + ACCOUNT_COLUMN_WIDTH - 12
        self.textbox.insert("end", "-" * separator_width + "\n", "default")

        for job in jobs + server_rows:
            line = int(self.textbox.index("end-1c").split(".")[0])
            self._diagnostic_jobs[line] = job
            self.textbox.insert("end", self._format_job_line(job), self._get_state_tag(job))
        hidden = live.server_queue["total"] - len(server_rows) if live.server_queue else 0
        if hidden > 0:
            self.textbox.insert("end", f"... 서버 대기 {hidden}건 더 있음 (목록은 앞 {len(server_rows)}건만)\n",
                                "server_queued")

    def _show_diagnostics(self, event):
        line = int(self.textbox.index(f"@{event.x},{event.y}").split(".")[0])
        job = self._diagnostic_jobs.get(line)
        if job:
            from ui.diagnostics import show_job_diagnostics
            show_job_diagnostics(self, job)

    def _show_borrowed_gpu_log(self, event):
        """NCP·AWS job 을 더블클릭하면 실행 중 로그(끝나면 업로드된 로그)를 띄운다."""
        line = int(self.textbox.index(f"@{event.x},{event.y}").split(".")[0])
        job = self._diagnostic_jobs.get(line)
        if not job or not is_borrowed_gpu_job(job):
            return
        job_id = safe_text(job.get("job_id"), "")
        popup = ctk.CTkToplevel(self)
        popup.title(f"{source_label(job.get('source'))} Job Log: {job_id}")
        popup.geometry("900x600")
        textbox = ctk.CTkTextbox(popup, font=ctk.CTkFont(family="Consolas", size=12))

        def load():
            textbox.delete("1.0", "end")
            textbox.insert("end", f"Loading log for job {job_id}...")
            run_detached(popup, task=lambda: get_job_log(job_id, job),
                         on_success=lambda content: self._replace_text(textbox, content),
                         on_error=lambda exc: self._replace_text(textbox, f"Error fetching log: {exc}"))
        ctk.CTkButton(popup, text="Refresh", width=120, command=load).pack(padx=10, pady=5)
        textbox.pack(fill="both", expand=True, padx=10, pady=10)
        load()

    @staticmethod
    def _replace_text(textbox, content):
        textbox.delete("1.0", "end")
        textbox.insert("end", content)
        textbox.see("end")

    def _state_priority(self, job):
        priorities = {"R": 1, "RUNNING": 1, "PD": 2, "PENDING": 2, "BOOT": 3, "IDLE": 3, "STOP": 3}
        return priorities.get(normalized_state(job.get("state")), 99)

    def _format_job_line(self, job):
        state = safe_text(job.get("state"))
        return (
            f"{source_label(job.get('source')):8} "
            f"{service_label(job):{SERVICE_COLUMN_WIDTH}} "
            f"{cell(job.get('job_id'), 8)} "
            f"{cell(job.get('partition'), 14)} "
            f"{cell(job.get('name'), 20)} "
            f"{cell(job.get('user'), 12)} "
            f"{cell(account_id(job), ACCOUNT_ID_COLUMN_WIDTH)} "
            f"{cell(account_email(job), ACCOUNT_COLUMN_WIDTH)} "
            f"{state[:4]:4} "
            f"{cell(job.get('time'), 8)} "
            f"{cell(job.get('nodes'), 6)} "
            f"{safe_text(job.get('nodelist'))}\n"
        )

    def _get_state_tag(self, job):
        state = normalized_state(job.get("state"))
        source = safe_text(job.get("source"), "slurm").lower()
        if is_server_queued(job):
            return "server_queued"
        if is_laidd_job(job):
            if state in ("R", "RUNNING"):
                return "laidd_running"
            if state in ("PD", "PENDING"):
                return "laidd_pending"
            return "laidd_default"
        if source in ("ncp", "aws"):
            return borrowed_live_tag(source, state)
        if source == "vessl":
            if state in ("R", "RUNNING"):
                return "vessl_running"
            if state in ("PD", "PENDING"):
                return "vessl_pending"
        if state in ("R", "RUNNING"):
            return "running"
        if state in ("PD", "PENDING"):
            return "pending"
        if state in ("CA", "CD", "F", "FAILED", "CANCELLED", "TIMEOUT"):
            return "error"
        return "default"

    def _begin_refresh(self):
        self._refreshing = True
        self.refresh_button.configure(state="disabled")

    def _finish_refresh(self):
        self.refresh_button.configure(state="normal")
        self._refreshing = False

    def _show_error(self, message):
        self.textbox.delete("1.0", "end")
        self.textbox.insert("end", f"\n {message}\n", "error")

    def refresh(self):
        self.cancel_background_tasks()
        self._refreshing = False
        self.fetch_and_render()

    def destroy(self):
        self.cancel_background_tasks()
        self.stop_auto_refresh()
        super().destroy()
