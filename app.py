import json
import os
import threading
import queue
from dataclasses import dataclass
from datetime import datetime

import requests
import tkinter as tk
from tkinter import ttk, messagebox, filedialog
from tkinter.scrolledtext import ScrolledText

CONFIG_FILENAME = "config.json"
DEFAULT_SYSTEM_PROMPT = (
    "你是资深技术经理，请根据提交记录生成中文工作报告，输出包含：项目概览、主要变更、风险与待办、工作量统计。"
)
REPORT_TEMPLATES = {
    "日报": (
        "你是资深技术经理，请针对单个项目的提交记录生成“日报”。要求：\n"
        "- 只依据提交记录，不要猜测不可验证的内容\n"
        "- 输出结构固定：今日概览、完成事项、风险/阻塞、数据统计\n"
        "- 完成事项按功能点归类，避免逐条复述提交\n"
        "- 没有风险/阻塞则写“暂无明显风险/阻塞”\n"
        "- 数据统计包含提交数与主要方向\n"
        "- 输出中文，200-300字，条理清晰"
    ),
    "周报": (
        "你是技术负责人，请针对单个项目的提交记录生成“周报”。要求：\n"
        "- 只依据提交记录，不要臆测\n"
        "- 输出结构固定：本周概览、关键进展、质量/风险、数据统计\n"
        "- 关键进展按功能点归类，不逐条列提交\n"
        "- 质量/风险若无法判断写“暂无明显风险”\n"
        "- 数据统计包含提交数与主要方向\n"
        "- 输出中文，300-500字，条理清晰"
    ),
}


@dataclass
class GitLabConfig:
    base_url: str
    username: str
    secret: str
    auth_type: str  # password | token
    start_date: str
    end_date: str
    verify_ssl: bool
    only_mine: bool
    author_keywords: list
    all_branches: bool
    read_code: bool
    diff_commit_limit: int
    diff_char_limit: int


@dataclass
class LLMConfig:
    base_url: str
    api_key: str
    model: str
    temperature: float
    max_tokens: int
    system_prompt: str
    timeout: int


class GitLabReporterApp:
    def __init__(self, root: tk.Tk) -> None:
        self.root = root
        self.root.title("GitLab 提交报告生成器")
        self.queue: "queue.Queue[tuple]" = queue.Queue()
        self.config_path = os.path.join(os.getcwd(), CONFIG_FILENAME)
        self.current_report_type = "自定义"
        self.last_custom_prompt = DEFAULT_SYSTEM_PROMPT

        self._build_ui()
        self._load_config(silent=True)
        self._poll_queue()

    def _build_ui(self) -> None:
        self.root.geometry("980x860")
        self.root.minsize(900, 720)

        main = ttk.Frame(self.root, padding=10)
        main.grid(row=0, column=0, sticky="nsew")
        self.root.rowconfigure(0, weight=1)
        self.root.columnconfigure(0, weight=1)
        main.rowconfigure(0, weight=1)
        main.columnconfigure(0, weight=1)

        paned = ttk.PanedWindow(main, orient=tk.HORIZONTAL)
        paned.grid(row=0, column=0, sticky="nsew")

        left_frame = ttk.Frame(paned)
        right_frame = ttk.Frame(paned)
        left_frame.rowconfigure(0, weight=1)
        left_frame.columnconfigure(0, weight=1)
        left_frame.columnconfigure(1, weight=0)

        paned.add(left_frame, weight=4)
        paned.add(right_frame, weight=1)
        def _set_initial_sash(retries=0):
            width = paned.winfo_width()
            if width <= 1 and retries < 10:
                self.root.after(100, lambda: _set_initial_sash(retries + 1))
                return
            paned.sashpos(0, int(width * 0.62))

        self.root.after(100, _set_initial_sash)

        settings_canvas = tk.Canvas(left_frame, highlightthickness=0)
        settings_scroll = ttk.Scrollbar(left_frame, orient="vertical", command=settings_canvas.yview)
        settings_canvas.configure(yscrollcommand=settings_scroll.set)

        settings_canvas.grid(row=0, column=0, sticky="nsew")
        settings_scroll.grid(row=0, column=1, sticky="ns")

        settings_frame = ttk.Frame(settings_canvas)
        settings_window = settings_canvas.create_window((0, 0), window=settings_frame, anchor="nw")

        def _sync_scrollregion(_event=None):
            settings_canvas.configure(scrollregion=settings_canvas.bbox("all"))

        def _sync_canvas_width(event):
            settings_canvas.itemconfigure(settings_window, width=event.width)

        def _on_mousewheel(event):
            settings_canvas.yview_scroll(int(-1 * (event.delta / 120)), "units")

        settings_frame.bind("<Configure>", _sync_scrollregion)
        settings_canvas.bind("<Configure>", _sync_canvas_width)
        settings_canvas.bind("<MouseWheel>", _on_mousewheel)
        settings_frame.bind("<MouseWheel>", _on_mousewheel)

        log_frame = ttk.Frame(right_frame)
        log_frame.pack(fill=tk.BOTH, expand=True, padx=(10, 0))

        config_frame = ttk.LabelFrame(settings_frame, text="GitLab 配置", padding=10)
        config_frame.pack(fill=tk.X)

        ttk.Label(config_frame, text="GitLab 地址").grid(row=0, column=0, sticky=tk.W)
        self.gitlab_url = ttk.Entry(config_frame, width=50)
        self.gitlab_url.insert(0, "https://gitlab.com")
        self.gitlab_url.grid(row=0, column=1, sticky=tk.W, padx=6, pady=4)

        ttk.Label(config_frame, text="用户名").grid(row=1, column=0, sticky=tk.W)
        self.username = ttk.Entry(config_frame, width=50)
        self.username.grid(row=1, column=1, sticky=tk.W, padx=6, pady=4)

        ttk.Label(config_frame, text="密码 / Token").grid(row=2, column=0, sticky=tk.W)
        self.secret = ttk.Entry(config_frame, width=50, show="*")
        self.secret.grid(row=2, column=1, sticky=tk.W, padx=6, pady=4)

        ttk.Label(config_frame, text="认证方式").grid(row=3, column=0, sticky=tk.W)
        self.auth_type = ttk.Combobox(config_frame, values=["账号密码", "个人访问令牌"], state="readonly", width=47)
        self.auth_type.current(0)
        self.auth_type.grid(row=3, column=1, sticky=tk.W, padx=6, pady=4)

        ttk.Label(config_frame, text="作者关键字(可选，逗号分隔)").grid(row=4, column=0, sticky=tk.W)
        self.author_keywords = ttk.Entry(config_frame, width=50)
        self.author_keywords.grid(row=4, column=1, sticky=tk.W, padx=6, pady=4)

        ttk.Label(config_frame, text="开始日期 (YYYY-MM-DD)").grid(row=5, column=0, sticky=tk.W)
        self.start_date = ttk.Entry(config_frame, width=20)
        self.start_date.grid(row=5, column=1, sticky=tk.W, padx=6, pady=4)

        ttk.Label(config_frame, text="结束日期 (YYYY-MM-DD)").grid(row=6, column=0, sticky=tk.W)
        self.end_date = ttk.Entry(config_frame, width=20)
        self.end_date.grid(row=6, column=1, sticky=tk.W, padx=6, pady=4)

        self.verify_ssl = tk.BooleanVar(value=True)
        self.only_mine = tk.BooleanVar(value=True)
        self.all_branches = tk.BooleanVar(value=True)
        self.read_code = tk.BooleanVar(value=False)
        options_frame = ttk.Frame(config_frame)
        options_frame.grid(row=7, column=1, sticky=tk.W, padx=6, pady=4)
        ttk.Checkbutton(options_frame, text="仅本人提交", variable=self.only_mine).pack(side=tk.LEFT)
        ttk.Checkbutton(options_frame, text="所有分支", variable=self.all_branches).pack(side=tk.LEFT, padx=12)
        ttk.Checkbutton(options_frame, text="读取代码", variable=self.read_code).pack(side=tk.LEFT, padx=12)
        ttk.Checkbutton(options_frame, text="校验 SSL 证书", variable=self.verify_ssl).pack(side=tk.LEFT, padx=12)

        ttk.Label(config_frame, text="读取代码提交数上限").grid(row=8, column=0, sticky=tk.W)
        self.diff_commit_limit = ttk.Entry(config_frame, width=10)
        self.diff_commit_limit.insert(0, "15")
        self.diff_commit_limit.grid(row=8, column=1, sticky=tk.W, padx=6, pady=4)

        ttk.Label(config_frame, text="每条 diff 字符上限").grid(row=9, column=0, sticky=tk.W)
        self.diff_char_limit = ttk.Entry(config_frame, width=10)
        self.diff_char_limit.insert(0, "1200")
        self.diff_char_limit.grid(row=9, column=1, sticky=tk.W, padx=6, pady=4)

        llm_frame = ttk.LabelFrame(settings_frame, text="大模型配置（OpenAI 兼容接口）", padding=10)
        llm_frame.pack(fill=tk.X, pady=(10, 0))

        ttk.Label(llm_frame, text="Base URL").grid(row=0, column=0, sticky=tk.W)
        self.llm_base_url = ttk.Entry(llm_frame, width=50)
        self.llm_base_url.insert(0, "https://api.openai.com")
        self.llm_base_url.grid(row=0, column=1, sticky=tk.W, padx=6, pady=4)

        ttk.Label(llm_frame, text="API Key").grid(row=1, column=0, sticky=tk.W)
        self.llm_api_key = ttk.Entry(llm_frame, width=50, show="*")
        self.llm_api_key.grid(row=1, column=1, sticky=tk.W, padx=6, pady=4)

        ttk.Label(llm_frame, text="模型").grid(row=2, column=0, sticky=tk.W)
        self.llm_model = ttk.Entry(llm_frame, width=30)
        self.llm_model.insert(0, "gpt-4o-mini")
        self.llm_model.grid(row=2, column=1, sticky=tk.W, padx=6, pady=4)

        ttk.Label(llm_frame, text="温度").grid(row=3, column=0, sticky=tk.W)
        self.llm_temperature = ttk.Entry(llm_frame, width=10)
        self.llm_temperature.insert(0, "0.2")
        self.llm_temperature.grid(row=3, column=1, sticky=tk.W, padx=6, pady=4)

        ttk.Label(llm_frame, text="最大输出 tokens").grid(row=4, column=0, sticky=tk.W)
        self.llm_max_tokens = ttk.Entry(llm_frame, width=10)
        self.llm_max_tokens.insert(0, "800")
        self.llm_max_tokens.grid(row=4, column=1, sticky=tk.W, padx=6, pady=4)

        ttk.Label(llm_frame, text="报告类型").grid(row=5, column=0, sticky=tk.W)
        self.report_type = ttk.Combobox(llm_frame, values=["日报", "周报", "自定义"], state="readonly", width=30)
        self.report_type.set("自定义")
        self.report_type.grid(row=5, column=1, sticky=tk.W, padx=6, pady=4)
        self.report_type.bind("<<ComboboxSelected>>", self._on_report_type_change)

        ttk.Label(llm_frame, text="系统提示").grid(row=6, column=0, sticky=tk.W)
        self.llm_system_prompt = ScrolledText(llm_frame, width=70, height=6)
        self.llm_system_prompt.insert(tk.END, DEFAULT_SYSTEM_PROMPT)
        self.llm_system_prompt.grid(row=6, column=1, sticky=tk.W, padx=6, pady=4)

        ttk.Label(llm_frame, text="请求超时(秒)").grid(row=7, column=0, sticky=tk.W)
        self.llm_timeout = ttk.Entry(llm_frame, width=10)
        self.llm_timeout.insert(0, "60")
        self.llm_timeout.grid(row=7, column=1, sticky=tk.W, padx=6, pady=4)

        output_frame = ttk.LabelFrame(settings_frame, text="报告输出", padding=10)
        output_frame.pack(fill=tk.X, pady=(10, 0))

        ttk.Label(output_frame, text="保存路径").grid(row=0, column=0, sticky=tk.W)
        self.output_path = ttk.Entry(output_frame, width=60)
        default_path = os.path.join(os.getcwd(), "reports", f"gitlab_report_{datetime.now().strftime('%Y%m%d_%H%M%S')}.md")
        self.output_path.insert(0, default_path)
        self.output_path.grid(row=0, column=1, sticky=tk.W, padx=6, pady=4)

        ttk.Button(output_frame, text="选择", command=self._choose_output).grid(row=0, column=2, padx=6)

        action_frame = ttk.Frame(settings_frame)
        action_frame.pack(fill=tk.X, pady=(10, 0))

        self.run_button = ttk.Button(action_frame, text="开始生成报告", command=self._start)
        self.run_button.pack(side=tk.LEFT)

        ttk.Button(action_frame, text="保存配置", command=self._save_config).pack(side=tk.LEFT, padx=6)
        ttk.Button(action_frame, text="加载配置", command=self._load_config).pack(side=tk.LEFT, padx=6)
        ttk.Button(action_frame, text="清空日志", command=self._clear_log).pack(side=tk.LEFT, padx=6)

        log_group = ttk.LabelFrame(log_frame, text="运行日志", padding=10)
        log_group.pack(fill=tk.BOTH, expand=True)
        self.log = ScrolledText(log_group, height=18)
        self.log.pack(fill=tk.BOTH, expand=True)

    def _choose_output(self) -> None:
        path = filedialog.asksaveasfilename(
            defaultextension=".md",
            filetypes=[("Markdown", "*.md"), ("Text", "*.txt")],
            initialfile=os.path.basename(self.output_path.get()) or "gitlab_report.md",
        )
        if path:
            self.output_path.delete(0, tk.END)
            self.output_path.insert(0, path)

    def _clear_log(self) -> None:
        self.log.delete("1.0", tk.END)

    def _on_report_type_change(self, _event=None) -> None:
        selected = self.report_type.get()
        if self.current_report_type == "自定义" and selected != "自定义":
            self.last_custom_prompt = self.llm_system_prompt.get("1.0", tk.END).strip()
        if selected in REPORT_TEMPLATES:
            self._set_system_prompt(REPORT_TEMPLATES[selected])
        elif selected == "自定义" and self.last_custom_prompt:
            self._set_system_prompt(self.last_custom_prompt)
        self.current_report_type = selected

    def _save_config(self) -> None:
        data = self._collect_config_for_save()
        try:
            with open(self.config_path, "w", encoding="utf-8") as f:
                json.dump(data, f, ensure_ascii=False, indent=2)
        except OSError as exc:
            messagebox.showerror("保存失败", f"无法写入配置文件：{exc}")
            return
        self._log(f"配置已保存：{self.config_path}\n")
        messagebox.showinfo("保存成功", f"配置已保存：{self.config_path}")

    def _load_config(self, silent: bool = False) -> None:
        if not os.path.exists(self.config_path):
            if not silent:
                messagebox.showwarning("未找到配置", f"配置文件不存在：{self.config_path}")
            return
        try:
            with open(self.config_path, "r", encoding="utf-8") as f:
                data = json.load(f)
        except (OSError, json.JSONDecodeError) as exc:
            if not silent:
                messagebox.showerror("加载失败", f"配置文件读取失败：{exc}")
            return
        self._apply_config(data)
        if not silent:
            self._log(f"配置已加载：{self.config_path}\n")
            messagebox.showinfo("加载成功", f"配置已加载：{self.config_path}")

    def _start(self) -> None:
        try:
            gitlab_config = self._collect_gitlab_config()
            llm_config = self._collect_llm_config()
        except ValueError as exc:
            messagebox.showerror("输入错误", str(exc))
            return

        self.run_button.config(state=tk.DISABLED)
        self._log("开始执行任务...\n")
        worker = threading.Thread(target=self._run_task, args=(gitlab_config, llm_config), daemon=True)
        worker.start()

    def _collect_gitlab_config(self) -> GitLabConfig:
        base_url = self.gitlab_url.get().strip()
        username = self.username.get().strip()
        secret = self.secret.get().strip()
        start_date = self.start_date.get().strip()
        end_date = self.end_date.get().strip()
        author_keywords = self.author_keywords.get().strip()
        diff_commit_limit = self.diff_commit_limit.get().strip()
        diff_char_limit = self.diff_char_limit.get().strip()
        if not base_url:
            raise ValueError("请输入 GitLab 地址")
        if not username:
            raise ValueError("请输入用户名")
        if not secret:
            raise ValueError("请输入密码或 Token")
        self._validate_date(start_date, "开始日期")
        self._validate_date(end_date, "结束日期")
        if start_date > end_date:
            raise ValueError("开始日期不能晚于结束日期")
        try:
            diff_commit_limit_val = int(diff_commit_limit)
        except ValueError as exc:
            raise ValueError("读取代码提交数上限必须是整数") from exc
        try:
            diff_char_limit_val = int(diff_char_limit)
        except ValueError as exc:
            raise ValueError("每条 diff 字符上限必须是整数") from exc
        if diff_commit_limit_val <= 0:
            raise ValueError("读取代码提交数上限必须大于 0")
        if diff_char_limit_val <= 0:
            raise ValueError("每条 diff 字符上限必须大于 0")
        auth_type = "password" if self.auth_type.get() == "账号密码" else "token"
        return GitLabConfig(
            base_url=base_url,
            username=username,
            secret=secret,
            auth_type=auth_type,
            start_date=start_date,
            end_date=end_date,
            verify_ssl=self.verify_ssl.get(),
            only_mine=self.only_mine.get(),
            author_keywords=[item.strip() for item in author_keywords.split(",") if item.strip()],
            all_branches=self.all_branches.get(),
            read_code=self.read_code.get(),
            diff_commit_limit=diff_commit_limit_val,
            diff_char_limit=diff_char_limit_val,
        )

    def _collect_llm_config(self) -> LLMConfig:
        base_url = self.llm_base_url.get().strip()
        api_key = self.llm_api_key.get().strip()
        model = self.llm_model.get().strip()
        temperature = self.llm_temperature.get().strip()
        max_tokens = self.llm_max_tokens.get().strip()
        timeout = self.llm_timeout.get().strip()
        system_prompt = self.llm_system_prompt.get("1.0", tk.END).strip()

        if not base_url:
            raise ValueError("请输入大模型 Base URL")
        if not api_key:
            raise ValueError("请输入大模型 API Key")
        if not model:
            raise ValueError("请输入模型名称")

        try:
            temperature_val = float(temperature)
        except ValueError as exc:
            raise ValueError("温度必须是数字") from exc
        try:
            max_tokens_val = int(max_tokens)
        except ValueError as exc:
            raise ValueError("最大 tokens 必须是整数") from exc
        try:
            timeout_val = int(timeout)
        except ValueError as exc:
            raise ValueError("超时必须是整数") from exc

        return LLMConfig(
            base_url=base_url,
            api_key=api_key,
            model=model,
            temperature=temperature_val,
            max_tokens=max_tokens_val,
            system_prompt=system_prompt,
            timeout=timeout_val,
        )

    def _validate_date(self, date_str: str, label: str) -> None:
        try:
            datetime.strptime(date_str, "%Y-%m-%d")
        except ValueError as exc:
            raise ValueError(f"{label}格式应为 YYYY-MM-DD") from exc

    def _collect_config_for_save(self) -> dict:
        if self.report_type.get() == "自定义":
            self.last_custom_prompt = self.llm_system_prompt.get("1.0", tk.END).strip()
        return {
            "version": 1,
            "gitlab": {
                "base_url": self.gitlab_url.get().strip(),
                "username": self.username.get().strip(),
                "secret": self.secret.get().strip(),
                "auth_type": self.auth_type.get(),
                "author_keywords": self.author_keywords.get().strip(),
                "start_date": self.start_date.get().strip(),
                "end_date": self.end_date.get().strip(),
                "verify_ssl": self.verify_ssl.get(),
                "only_mine": self.only_mine.get(),
                "all_branches": self.all_branches.get(),
                "read_code": self.read_code.get(),
                "diff_commit_limit": self.diff_commit_limit.get().strip(),
                "diff_char_limit": self.diff_char_limit.get().strip(),
            },
            "llm": {
                "base_url": self.llm_base_url.get().strip(),
                "api_key": self.llm_api_key.get().strip(),
                "model": self.llm_model.get().strip(),
                "temperature": self.llm_temperature.get().strip(),
                "max_tokens": self.llm_max_tokens.get().strip(),
                "system_prompt": self.llm_system_prompt.get("1.0", tk.END).strip(),
                "report_type": self.report_type.get(),
                "custom_prompt": self.last_custom_prompt,
                "timeout": self.llm_timeout.get().strip(),
            },
            "output": {
                "path": self.output_path.get().strip(),
            },
        }

    def _apply_config(self, data: dict) -> None:
        gitlab = data.get("gitlab", {})
        llm = data.get("llm", {})
        output = data.get("output", {})

        self._set_entry(self.gitlab_url, gitlab.get("base_url", ""))
        self._set_entry(self.username, gitlab.get("username", ""))
        self._set_entry(self.secret, gitlab.get("secret", ""))
        self._set_entry(self.author_keywords, gitlab.get("author_keywords", ""))
        self._set_entry(self.start_date, gitlab.get("start_date", ""))
        self._set_entry(self.end_date, gitlab.get("end_date", ""))
        self._set_entry(self.diff_commit_limit, str(gitlab.get("diff_commit_limit", "15")))
        self._set_entry(self.diff_char_limit, str(gitlab.get("diff_char_limit", "1200")))
        auth_type = gitlab.get("auth_type", "")
        if auth_type in self.auth_type["values"]:
            self.auth_type.set(auth_type)
        self.verify_ssl.set(bool(gitlab.get("verify_ssl", True)))
        self.only_mine.set(bool(gitlab.get("only_mine", True)))
        self.all_branches.set(bool(gitlab.get("all_branches", True)))
        self.read_code.set(bool(gitlab.get("read_code", False)))

        self._set_entry(self.llm_base_url, llm.get("base_url", ""))
        self._set_entry(self.llm_api_key, llm.get("api_key", ""))
        self._set_entry(self.llm_model, llm.get("model", ""))
        self._set_entry(self.llm_temperature, str(llm.get("temperature", "")))
        self._set_entry(self.llm_max_tokens, str(llm.get("max_tokens", "")))
        self._set_entry(self.llm_timeout, str(llm.get("timeout", "")))
        report_type = llm.get("report_type", "自定义")
        if report_type not in self.report_type["values"]:
            report_type = "自定义"
        self.report_type.set(report_type)
        self.current_report_type = report_type
        self.last_custom_prompt = llm.get("custom_prompt", "")
        system_prompt = llm.get("system_prompt", "")
        if system_prompt:
            self._set_system_prompt(system_prompt)
        elif report_type in REPORT_TEMPLATES:
            self._set_system_prompt(REPORT_TEMPLATES[report_type])

        self._set_entry(self.output_path, output.get("path", ""))

    @staticmethod
    def _set_entry(entry: ttk.Entry, value: str) -> None:
        entry.delete(0, tk.END)
        entry.insert(0, value)

    def _set_system_prompt(self, text: str) -> None:
        self.llm_system_prompt.delete("1.0", tk.END)
        self.llm_system_prompt.insert(tk.END, text)

    def _run_task(self, gitlab_config: GitLabConfig, llm_config: LLMConfig) -> None:
        try:
            report = generate_report(gitlab_config, llm_config, self._log)
            output_path = self.output_path.get().strip()
            if not output_path:
                raise RuntimeError("输出路径不能为空")
            output_dir = os.path.dirname(output_path)
            if output_dir:
                os.makedirs(output_dir, exist_ok=True)
            with open(output_path, "w", encoding="utf-8") as f:
                f.write(report)
            self.queue.put(("done", output_path))
        except Exception as exc:
            self.queue.put(("error", str(exc)))

    def _log(self, message: str) -> None:
        self.queue.put(("log", message))

    def _poll_queue(self) -> None:
        try:
            while True:
                item = self.queue.get_nowait()
                if item[0] == "log":
                    self.log.insert(tk.END, item[1])
                    self.log.see(tk.END)
                elif item[0] == "done":
                    self.log.insert(tk.END, f"\n完成！报告已保存：{item[1]}\n")
                    self.run_button.config(state=tk.NORMAL)
                    messagebox.showinfo("完成", f"报告已保存：{item[1]}")
                elif item[0] == "error":
                    self.log.insert(tk.END, f"\n发生错误：{item[1]}\n")
                    self.run_button.config(state=tk.NORMAL)
                    messagebox.showerror("执行失败", item[1])
        except queue.Empty:
            pass
        self.root.after(200, self._poll_queue)


def generate_report(config: GitLabConfig, llm_config: LLMConfig, log_cb) -> str:
    session = create_gitlab_session(config)
    api_base = config.base_url.rstrip("/") + "/api/v4"

    log_cb("连接 GitLab 并获取当前用户...\n")
    current_user = gitlab_get(session, f"{api_base}/user", timeout=llm_config.timeout)
    log_cb(f"登录成功：{current_user.get('username', '')}\n")
    log_cb(f"分支范围：{'所有分支' if config.all_branches else '默认分支'}\n")

    log_cb("获取项目列表...\n")
    projects = list_projects(session, api_base, timeout=llm_config.timeout)
    log_cb(f"项目数量：{len(projects)}\n")

    report_sections = [
        "# GitLab 提交报告",
        "",
        f"- 账号：{config.username}",
        f"- 时间范围：{config.start_date} ~ {config.end_date}",
        f"- 分支范围：{'所有分支' if config.all_branches else '默认分支'}",
        f"- 生成时间：{datetime.now().strftime('%Y-%m-%d %H:%M:%S')}",
        "",
    ]

    total_projects = 0
    total_commits = 0

    author_keys = set()
    if config.only_mine:
        author_keys = {
            str(config.username).strip(),
            str(current_user.get("username", "")).strip(),
            str(current_user.get("name", "")).strip(),
            str(current_user.get("email", "")).strip(),
            str(current_user.get("public_email", "")).strip(),
        }
        author_keys.update(config.author_keywords or [])
        author_keys = {key.lower() for key in author_keys if key}

    for project in projects:
        project_name = project.get("path_with_namespace") or project.get("name")
        log_cb(f"\n处理项目：{project_name}\n")
        author_param = config.username if config.only_mine else ""
        commits, raw_count = list_commits(
            session,
            api_base,
            project["id"],
            config.start_date,
            config.end_date,
            author_param,
            author_keys,
            config.all_branches,
            timeout=llm_config.timeout,
        )
        if config.only_mine and raw_count > 0 and not commits:
            log_cb("发现提交记录，但作者过滤后为 0。请检查作者关键字或取消“仅本人提交”。\n")
        if not commits:
            log_cb("无提交记录，跳过。\n")
            continue

        total_projects += 1
        total_commits += len(commits)
        if config.read_code:
            log_cb(
                f"已开启读取代码，将提取部分提交的 diff 作为上下文（提交数上限 {config.diff_commit_limit}，每条 {config.diff_char_limit} 字符）。\n"
            )
        log_cb(f"提交数：{len(commits)}，开始调用大模型...\n")
        commit_context = build_commit_context(
            session,
            api_base,
            project["id"],
            commits,
            include_diff=config.read_code,
            max_diff_commits=config.diff_commit_limit,
            max_diff_chars=config.diff_char_limit,
            timeout=llm_config.timeout,
            log_cb=log_cb,
        )
        summary = summarize_with_llm(project_name, commits, commit_context, config, llm_config)

        report_sections.append(f"## {project_name}")
        report_sections.append("")
        report_sections.append(summary)
        report_sections.append("")

    report_sections.insert(6, f"- 项目数：{total_projects}")
    report_sections.insert(7, f"- 提交数：{total_commits}")
    report_sections.insert(8, "")

    if total_projects == 0:
        report_sections.append("未找到符合条件的提交记录。")

    return "\n".join(report_sections)


def create_gitlab_session(config: GitLabConfig) -> requests.Session:
    session = requests.Session()
    session.verify = config.verify_ssl
    if config.auth_type == "password":
        session.auth = (config.username, config.secret)
    else:
        session.headers.update({"PRIVATE-TOKEN": config.secret})
    return session


def gitlab_get(session: requests.Session, url: str, params=None, timeout: int = 60):
    response = session.get(url, params=params, timeout=timeout)
    if response.status_code >= 400:
        raise RuntimeError(f"GitLab API 调用失败：{response.status_code} {response.text}")
    return response.json()


def paginate_get(session: requests.Session, url: str, params=None, timeout: int = 60):
    items = []
    page = 1
    params = params or {}
    while True:
        merged_params = dict(params)
        merged_params.update({"page": page, "per_page": 100})
        response = session.get(url, params=merged_params, timeout=timeout)
        if response.status_code >= 400:
            raise RuntimeError(f"GitLab API 调用失败：{response.status_code} {response.text}")
        items.extend(response.json())
        next_page = response.headers.get("X-Next-Page")
        if not next_page:
            break
        page = int(next_page)
    return items


def list_projects(session: requests.Session, api_base: str, timeout: int) -> list:
    params = {
        "membership": True,
        "simple": True,
        "order_by": "last_activity_at",
        "sort": "desc",
    }
    return paginate_get(session, f"{api_base}/projects", params=params, timeout=timeout)


def list_commits(
    session: requests.Session,
    api_base: str,
    project_id: int,
    start_date: str,
    end_date: str,
    author: str,
    author_keys: set,
    all_branches: bool,
    timeout: int,
) -> tuple:
    params = {
        "since": f"{start_date}T00:00:00Z",
        "until": f"{end_date}T23:59:59Z",
    }
    commits = []
    total_fetched = 0
    url = f"{api_base}/projects/{project_id}/repository/commits"

    if all_branches:
        commit_map = {}
        branches = list_branches(session, api_base, project_id, timeout=timeout)
        for branch in branches:
            branch_params = dict(params)
            branch_params["ref_name"] = branch.get("name")
            if author:
                branch_params["author"] = author
            branch_commits = paginate_get(session, url, params=branch_params, timeout=timeout)
            total_fetched += len(branch_commits)
            if not branch_commits and author:
                branch_params.pop("author", None)
                branch_commits = paginate_get(session, url, params=branch_params, timeout=timeout)
                total_fetched += len(branch_commits)
            for item in branch_commits:
                commit_id = item.get("id") or item.get("sha") or item.get("short_id")
                if commit_id and commit_id not in commit_map:
                    commit_map[commit_id] = item
        commits = list(commit_map.values())
    else:
        if author:
            params["author"] = author
            commits = paginate_get(session, url, params=params, timeout=timeout)
        if not commits:
            params.pop("author", None)
            commits = paginate_get(session, url, params=params, timeout=timeout)
        total_fetched = len(commits)

    if author_keys:
        filtered = []
        for item in commits:
            author_name = (item.get("author_name") or "").lower()
            committer_name = (item.get("committer_name") or "").lower()
            author_email = (item.get("author_email") or "").lower()
            if any(key in author_name or key in committer_name or key in author_email for key in author_keys):
                filtered.append(item)
        return filtered, total_fetched

    return commits, total_fetched


def list_branches(session: requests.Session, api_base: str, project_id: int, timeout: int) -> list:
    return paginate_get(session, f"{api_base}/projects/{project_id}/repository/branches", timeout=timeout)


def list_commit_diffs(session: requests.Session, api_base: str, project_id: int, commit_id: str, timeout: int) -> list:
    return gitlab_get(session, f"{api_base}/projects/{project_id}/repository/commits/{commit_id}/diff", timeout=timeout)


def build_commit_context(
    session: requests.Session,
    api_base: str,
    project_id: int,
    commits: list,
    include_diff: bool,
    max_diff_commits: int,
    max_diff_chars: int,
    timeout: int,
    log_cb=None,
) -> str:
    commit_lines = []
    max_commits = 200

    for item in commits[:max_commits]:
        date = (item.get("committed_date") or "")[:10]
        commit_lines.append(f"- {date} | {item.get('short_id')} | {item.get('title')}")

    if len(commits) > max_commits:
        commit_lines.append(f"- ... 省略 {len(commits) - max_commits} 条提交")

    sections = ["提交记录：\n" + "\n".join(commit_lines)]

    if include_diff:
        if log_cb:
            log_cb(f"读取代码 diff（最多 {max_diff_commits} 条提交）。\n")
        diff_sections = []
        for item in commits[:max_diff_commits]:
            commit_id = item.get("id") or item.get("sha") or ""
            short_id = item.get("short_id") or commit_id[:8]
            if not commit_id:
                continue
            diffs = list_commit_diffs(session, api_base, project_id, commit_id, timeout=timeout)
            diff_lines = [f"[{short_id}] {item.get('title', '')}".strip()]
            remaining = max_diff_chars
            for diff in diffs:
                path = diff.get("new_path") or diff.get("old_path") or ""
                diff_lines.append(f"文件: {path}")
                diff_text = diff.get("diff") or ""
                if diff_text:
                    snippet = diff_text[:remaining]
                    diff_lines.append("```diff")
                    diff_lines.append(snippet)
                    diff_lines.append("```")
                    remaining -= len(snippet)
                if remaining <= 0:
                    diff_lines.append("...已截断")
                    break
            diff_sections.append("\n".join(diff_lines))

        if diff_sections:
            sections.append("代码差异（节选）：\n" + "\n\n".join(diff_sections))
        if len(commits) > max_diff_commits:
            sections.append(f"注：仅展示前 {max_diff_commits} 条提交的差异。")

    return "\n\n".join(sections)

def summarize_with_llm(
    project_name: str,
    commits: list,
    commit_context: str,
    config: GitLabConfig,
    llm_config: LLMConfig,
) -> str:
    user_prompt = (
        "请根据以下 GitLab 提交记录生成报告，严格遵循系统提示中的输出结构和约束。\n"
        f"项目：{project_name}\n"
        f"时间范围：{config.start_date} ~ {config.end_date}\n"
        + commit_context
        + "\n\n"
        "输出要求：仅依据提交记录，不要臆测。"
    )

    try:
        response = call_llm(llm_config, user_prompt)
        return response.strip()
    except Exception as exc:
        return build_fallback_summary(commits, reason=str(exc))


def call_llm(llm_config: LLMConfig, user_prompt: str) -> str:
    base_url = llm_config.base_url.rstrip("/")
    if base_url.endswith("/v1"):
        url = base_url + "/chat/completions"
    else:
        url = base_url + "/v1/chat/completions"
    headers = {
        "Content-Type": "application/json",
        "Authorization": f"Bearer {llm_config.api_key}",
    }
    payload = {
        "model": llm_config.model,
        "temperature": llm_config.temperature,
        "max_tokens": llm_config.max_tokens,
        "messages": [
            {"role": "system", "content": llm_config.system_prompt},
            {"role": "user", "content": user_prompt},
        ],
    }
    response = requests.post(url, headers=headers, data=json.dumps(payload), timeout=llm_config.timeout)
    if response.status_code >= 400:
        raise RuntimeError(f"大模型调用失败：{response.status_code} {response.text}")
    data = response.json()
    if not data.get("choices"):
        raise RuntimeError("大模型返回内容为空")
    return data["choices"][0]["message"]["content"]


def build_fallback_summary(commits: list, reason: str) -> str:
    titles = [item.get("title") for item in commits[:20] if item.get("title")]
    summary_lines = [
        "大模型调用失败，已输出简化版报告：",
        f"- 失败原因：{reason}",
        f"- 提交数：{len(commits)}",
    ]
    if titles:
        summary_lines.append("- 代表性提交：")
        summary_lines.extend([f"  - {title}" for title in titles])
    else:
        summary_lines.append("- 代表性提交：暂无")
    return "\n".join(summary_lines)


if __name__ == "__main__":
    root = tk.Tk()
    app = GitLabReporterApp(root)
    root.mainloop()
