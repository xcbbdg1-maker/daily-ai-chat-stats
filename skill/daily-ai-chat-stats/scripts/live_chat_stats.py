#!/usr/bin/env python3
"""Always-on-top Windows widget for live daily AI chat character totals."""

from __future__ import annotations

import argparse
import json
import math
import os
import subprocess
import sys
import tempfile
import time
import tkinter as tk
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from tkinter import messagebox
from typing import Any, TextIO
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError


PLATFORMS = ("codex", "claude", "gemini")
PLATFORM_NAMES = {"codex": "Codex", "claude": "Claude", "gemini": "Gemini"}
STATUS_TEXT = {
    "ok": "可用",
    "empty": "目录存在，但没有会话日志",
    "unavailable": "未找到本地目录（不等于今日 0）",
    "unknown": "未知平台状态",
}

BG = "#0F172A"
CARD = "#172033"
TEXT = "#F8FAFC"
MUTED = "#94A3B8"
ACCENT = "#38BDF8"
POSITIVE = "#34D399"
WARNING = "#FBBF24"
ERROR = "#FB7185"


@dataclass
class GrowthResult:
    since_previous: int
    since_open: int
    new_day: bool


class GrowthTracker:
    def __init__(self) -> None:
        self.date_key: str | None = None
        self.baseline: int | None = None
        self.previous: int | None = None

    def update(self, date_key: str, total: int) -> GrowthResult:
        if self.date_key != date_key or self.baseline is None or self.previous is None:
            self.date_key = date_key
            self.baseline = total
            self.previous = total
            return GrowthResult(0, 0, True)
        result = GrowthResult(total - self.previous, total - self.baseline, False)
        self.previous = total
        return result

    def reset(self, date_key: str) -> None:
        self.date_key = date_key
        self.baseline = None
        self.previous = None


def safe_int(value: Any) -> int:
    if isinstance(value, bool):
        return 0
    if isinstance(value, int) and value >= 0:
        return value
    if isinstance(value, float) and math.isfinite(value) and value >= 0 and value.is_integer():
        return int(value)
    return 0


def metric_view(value: Any, *, required: bool = False) -> dict[str, int]:
    if required and not isinstance(value, dict):
        raise ValueError("统计结果缺少必要的汇总字段")
    source = value if isinstance(value, dict) else {}
    if required:
        for key in ("messages", "non_whitespace_characters"):
            raw = source.get(key)
            if safe_int(raw) != raw:
                raise ValueError(f"统计结果中的 {key} 不是非负整数")
    return {
        "messages": safe_int(source.get("messages")),
        "sessions": safe_int(source.get("sessions")),
        "characters": safe_int(source.get("characters")),
        "non_whitespace_characters": safe_int(source.get("non_whitespace_characters")),
    }


def sanitize_period_summary(value: Any) -> dict[str, Any]:
    if not isinstance(value, dict):
        raise ValueError("统计结果不是 JSON 对象")
    date_key = value.get("date")
    if not isinstance(date_key, str) or not date_key:
        raise ValueError("统计结果缺少日期")
    platforms_raw = value.get("platforms")
    if not isinstance(platforms_raw, dict):
        platforms_raw = {}
    platforms: dict[str, Any] = {}
    for platform in PLATFORMS:
        raw = platforms_raw.get(platform)
        raw = raw if isinstance(raw, dict) else {}
        status = raw.get("status")
        status = status if status in STATUS_TEXT else "unknown"
        has_platform = platform in platforms_raw
        platforms[platform] = {
            "status": status,
            "parse_errors": safe_int(raw.get("parse_errors")),
            "user": metric_view(raw.get("user"), required=has_platform),
            "assistant": metric_view(raw.get("assistant"), required=has_platform),
            "total": metric_view(raw.get("total"), required=has_platform),
        }
    total = metric_view(value.get("total"), required=True)
    total_raw = value.get("total") if isinstance(value.get("total"), dict) else {}
    total["user"] = metric_view(total_raw.get("user"), required=True)
    total["assistant"] = metric_view(total_raw.get("assistant"), required=True)
    return {"date": date_key, "platforms": platforms, "total": total}


def sanitize_summary(value: Any) -> dict[str, Any]:
    """Return only aggregate fields that the widget is allowed to display."""
    sanitized = sanitize_period_summary(value)
    periods_raw = value.get("periods") if isinstance(value, dict) else None
    periods: dict[str, Any] = {}
    if isinstance(periods_raw, dict):
        missing = [period for period in ("day", "week", "month", "year") if not isinstance(periods_raw.get(period), dict)]
        if missing:
            raise ValueError(f"多周期统计缺少：{', '.join(missing)}")
        for period in ("day", "week", "month", "year"):
            raw = periods_raw.get(period)
            if isinstance(raw, dict):
                periods[period] = sanitize_period_summary(raw)
    if "day" not in periods:
        periods["day"] = {
            "date": sanitized["date"],
            "platforms": sanitized["platforms"],
            "total": sanitized["total"],
        }
    sanitized["periods"] = periods
    return sanitized


def parse_stats_output(stdout: str) -> dict[str, Any]:
    try:
        value = json.loads(stdout)
    except json.JSONDecodeError as exc:
        raise ValueError("统计器返回了无效 JSON") from exc
    return sanitize_summary(value)


def format_count(value: int) -> str:
    return f"{value:,}"


def format_delta(value: int) -> str:
    if value > 0:
        return f"+{value:,}"
    if value < 0:
        return f"−{abs(value):,}"
    return "+0"


def growth_text(result: GrowthResult) -> tuple[str, str]:
    if result.new_day:
        return "正在建立增长基线", MUTED
    previous = format_delta(result.since_previous)
    since_open = format_delta(result.since_open)
    if result.since_previous < 0 or result.since_open < 0:
        return f"较上次 {previous} · 打开后 {since_open}（数据修订）", WARNING
    color = POSITIVE if result.since_previous > 0 or result.since_open > 0 else MUTED
    return f"较上次 {previous} · 打开后 {since_open}", color


def console_python() -> Path:
    executable = Path(sys.executable)
    if executable.name.lower() == "pythonw.exe":
        sibling = executable.with_name("python.exe")
        if sibling.exists():
            return sibling
    return executable


def build_backend_command(args: argparse.Namespace, target_date: str) -> list[str]:
    stats_script = Path(__file__).resolve().with_name("chat_stats.py")
    command = [
        str(console_python()),
        str(stats_script),
        "--format",
        "json",
        "--period",
        "all",
        "--date",
        target_date,
        "--timezone",
        args.timezone,
        "--sources",
        args.sources,
        "--gemini-history-mode",
        args.gemini_history_mode,
    ]
    if args.include_agents:
        command.append("--include-agents")
    if args.include_commands:
        command.append("--include-commands")
    for flag, value in (
        ("--codex-root", args.codex_root),
        ("--claude-root", args.claude_root),
        ("--gemini-root", args.gemini_root),
    ):
        if value:
            command.extend((flag, str(value)))
    for value in args.claude_desktop_root or ():
        command.extend(("--claude-desktop-root", str(value)))
    return command


class LiveChatStatsWidget:
    def __init__(self, root: tk.Tk, args: argparse.Namespace, *, auto_start: bool = True) -> None:
        self.root = root
        self.args = args
        self.tz = ZoneInfo(args.timezone)
        self.current_date = datetime.now(self.tz).date().isoformat()
        self.growth = GrowthTracker()
        self.process: subprocess.Popen[str] | None = None
        self.output_file: TextIO | None = None
        self.process_started = 0.0
        self.request_serial = 0
        self.active_request_id = 0
        self.request_date = ""
        self.pending_refresh = False
        self.closing = False
        self.poll_after: str | None = None
        self.refresh_after: str | None = None
        self.clock_after: str | None = None
        self.last_good_at: datetime | None = None
        self.last_good_date: str | None = None

        self._configure_window()
        self._build_ui()
        self._fit_window()
        self.root.protocol("WM_DELETE_WINDOW", self.close)
        self.root.bind("<Control-r>", lambda _event: self.request_refresh(manual=True))
        self.root.bind("<Control-t>", lambda _event: self._toggle_topmost_from_key())
        if auto_start:
            self.clock_after = self.root.after(250, self._clock_tick)
            self.root.after(50, self.request_refresh)

    def _configure_window(self) -> None:
        self.root.title("AI 对话累计统计")
        self.root.configure(bg=BG)
        self.root.resizable(False, False)
        width, height = 450, 520
        self.root.update_idletasks()
        x = max(0, self.root.winfo_screenwidth() - width - 28)
        self.root.geometry(f"{width}x{height}+{x}+48")
        self.root.attributes("-topmost", not self.args.no_topmost)

    def _fit_window(self) -> None:
        self.root.update_idletasks()
        width = 450
        height = max(520, self.root.winfo_reqheight() + 8)
        x = max(0, self.root.winfo_screenwidth() - width - 28)
        self.root.geometry(f"{width}x{height}+{x}+48")

    def _label(self, parent: tk.Misc, text: str = "", **kwargs: Any) -> tk.Label:
        options = {
            "text": text,
            "bg": kwargs.pop("bg", BG),
            "fg": kwargs.pop("fg", TEXT),
            "font": kwargs.pop("font", ("Microsoft YaHei UI", 10)),
        }
        options.update(kwargs)
        return tk.Label(parent, **options)

    def _build_ui(self) -> None:
        outer = tk.Frame(self.root, bg=BG, padx=22, pady=16)
        outer.pack(fill="both", expand=True)

        header = tk.Frame(outer, bg=BG)
        header.pack(fill="x")
        self._label(header, "AI 对话累计统计", font=("Microsoft YaHei UI", 14, "bold")).pack(side="left")
        self.date_label = self._label(header, self.current_date, fg=MUTED)
        self.date_label.pack(side="right")

        total_card = tk.Frame(outer, bg=CARD, padx=18, pady=14)
        total_card.pack(fill="x", pady=(14, 10))
        self._label(total_card, "今日可见对话字数", bg=CARD, fg=MUTED).pack(anchor="w")
        self.total_label = self._label(
            total_card, "—", bg=CARD, fg=ACCENT, font=("Segoe UI", 30, "bold")
        )
        self.total_label.pack(anchor="w")
        self.growth_label = self._label(total_card, "正在读取本地日志…", bg=CARD, fg=MUTED)
        self.growth_label.pack(anchor="w", pady=(1, 7))
        split = tk.Frame(total_card, bg=CARD)
        split.pack(fill="x")
        self.user_label = self._label(split, "你：—", bg=CARD)
        self.user_label.pack(side="left")
        self.ai_label = self._label(split, "AI：—", bg=CARD)
        self.ai_label.pack(side="left", padx=(28, 0))

        period_card = tk.Frame(outer, bg=CARD, padx=10, pady=10)
        period_card.pack(fill="x", pady=(0, 10))
        self.period_values: dict[str, tk.Label] = {}
        for column, (period, label_text) in enumerate(
            (("week", "本周累计"), ("month", "本月累计"), ("year", "本年累计"))
        ):
            cell = tk.Frame(period_card, bg=CARD)
            cell.grid(row=0, column=column, sticky="nsew", padx=4)
            self._label(cell, label_text, bg=CARD, fg=MUTED, font=("Microsoft YaHei UI", 9)).pack()
            value = self._label(cell, "—", bg=CARD, font=("Segoe UI", 15, "bold"))
            value.pack(pady=(3, 0))
            self.period_values[period] = value
            period_card.grid_columnconfigure(column, weight=1)

        self._label(
            outer,
            "按平台 · 日 / 周 / 月 / 年",
            fg=MUTED,
            font=("Microsoft YaHei UI", 9),
        ).pack(anchor="w", pady=(0, 4))
        platform_card = tk.Frame(outer, bg=CARD, padx=15, pady=9)
        platform_card.pack(fill="x")
        self.platform_values: dict[str, tk.Label] = {}
        self.platform_status: dict[str, tk.Label] = {}
        for row, platform in enumerate(PLATFORMS):
            self._label(
                platform_card,
                PLATFORM_NAMES[platform],
                bg=CARD,
                font=("Microsoft YaHei UI", 10, "bold"),
                width=8,
                anchor="w",
            ).grid(row=row, column=0, sticky="w", pady=6)
            value = self._label(
                platform_card,
                "—",
                bg=CARD,
                font=("Segoe UI", 10, "bold"),
                width=42,
                anchor="e",
            )
            value.grid(row=row, column=1, sticky="e", padx=(10, 12))
            status = self._label(platform_card, "等待刷新", bg=CARD, fg=MUTED, anchor="w")
            status.grid(row=row, column=2, sticky="w")
            self.platform_values[platform] = value
            self.platform_status[platform] = status
        platform_card.grid_columnconfigure(2, weight=1)

        controls = tk.Frame(outer, bg=BG)
        controls.pack(fill="x", pady=(13, 0))
        self.topmost_var = tk.BooleanVar(value=not self.args.no_topmost)
        self.topmost_button = tk.Checkbutton(
            controls,
            text="窗口置顶",
            variable=self.topmost_var,
            command=self._apply_topmost,
            bg=BG,
            fg=TEXT,
            activebackground=BG,
            activeforeground=TEXT,
            selectcolor=CARD,
            font=("Microsoft YaHei UI", 9),
        )
        self.topmost_button.pack(side="left")
        self.refresh_button = tk.Button(
            controls,
            text="立即刷新",
            command=lambda: self.request_refresh(manual=True),
            bg=CARD,
            fg=TEXT,
            activebackground="#22304A",
            activeforeground=TEXT,
            relief="flat",
            padx=12,
            pady=4,
            font=("Microsoft YaHei UI", 9),
        )
        self.refresh_button.pack(side="right")

        self.status_label = self._label(outer, f"每 {self.args.refresh_seconds:g} 秒刷新 · 仅显示汇总数字", fg=MUTED, anchor="w")
        self.status_label.pack(fill="x", pady=(10, 0))

    def _toggle_topmost_from_key(self) -> None:
        self.topmost_var.set(not self.topmost_var.get())
        self._apply_topmost()

    def _apply_topmost(self) -> None:
        enabled = bool(self.topmost_var.get())
        self.root.attributes("-topmost", enabled)
        if enabled:
            self.root.lift()

    def _clock_tick(self) -> None:
        if self.closing:
            return
        new_date = datetime.now(self.tz).date().isoformat()
        if new_date != self.current_date:
            previous_date = self.current_date
            self.current_date = new_date
            self.date_label.configure(text=new_date)
            self.growth.reset(new_date)
            self.root.title("AI 对话累计统计 · 正在切换日期")
            if self.last_good_date:
                self.status_label.configure(
                    text=f"日期已切换；当前仍显示 {self.last_good_date} 的数据，正在刷新 {new_date}",
                    fg=WARNING,
                )
            else:
                self.status_label.configure(text=f"日期已从 {previous_date} 切换到 {new_date}，正在刷新", fg=WARNING)
            self.pending_refresh = True
            if self.process is not None:
                self._stop_process()
            self.request_refresh(manual=True)
        self.clock_after = self.root.after(1000, self._clock_tick)

    def request_refresh(self, manual: bool = False) -> None:
        if self.closing:
            return
        if self.refresh_after is not None:
            try:
                self.root.after_cancel(self.refresh_after)
            except tk.TclError:
                pass
            self.refresh_after = None
        if self.process is not None:
            self.pending_refresh = True
            if manual:
                self.status_label.configure(text="正在刷新；已合并新的刷新请求…", fg=MUTED)
            return
        self.pending_refresh = False
        self.request_date = self.current_date
        self.request_serial += 1
        request_id = self.request_serial
        self.active_request_id = request_id
        command = build_backend_command(self.args, self.request_date)
        env = os.environ.copy()
        env["PYTHONDONTWRITEBYTECODE"] = "1"
        creationflags = getattr(subprocess, "CREATE_NO_WINDOW", 0) if os.name == "nt" else 0
        output_file = tempfile.TemporaryFile(mode="w+", encoding="utf-8", errors="replace")
        try:
            self.process = subprocess.Popen(
                command,
                cwd=str(Path(__file__).resolve().parent.parent),
                stdin=subprocess.DEVNULL,
                stdout=output_file,
                stderr=subprocess.DEVNULL,
                shell=False,
                creationflags=creationflags,
                env=env,
            )
        except OSError as exc:
            output_file.close()
            self.process = None
            self._show_failure(f"无法启动统计器：{exc}")
            self._schedule_next()
            return
        self.output_file = output_file
        self.process_started = time.monotonic()
        self.refresh_button.configure(state="disabled")
        self.status_label.configure(text="正在刷新本地日志…", fg=MUTED)
        self.poll_after = self.root.after(120, lambda: self._poll_process(request_id))

    def _poll_process(self, request_id: int) -> None:
        if self.closing or request_id != self.active_request_id or self.process is None:
            return
        self.poll_after = None
        if time.monotonic() - self.process_started > self.args.timeout_seconds:
            self._stop_process()
            self._show_failure("刷新超时，已保留上一次成功数据")
            self._after_refresh()
            return
        if self.process.poll() is None:
            self.poll_after = self.root.after(120, lambda: self._poll_process(request_id))
            return
        process = self.process
        self.process = None
        process.wait()
        output_file = self.output_file
        self.output_file = None
        stdout = ""
        if output_file is not None:
            output_file.seek(0)
            stdout = output_file.read()
            output_file.close()
        if self.request_date != self.current_date:
            self._after_refresh()
            return
        if process.returncode != 0:
            self._show_failure(f"刷新失败：统计器退出码 {process.returncode}")
            self._after_refresh()
            return
        try:
            summary = parse_stats_output(stdout)
        except ValueError as exc:
            self._show_failure(str(exc))
            self._after_refresh()
            return
        if summary["date"] != self.current_date:
            self._after_refresh()
            return
        self._apply_summary(summary)
        self._after_refresh()

    def _apply_summary(self, summary: dict[str, Any]) -> None:
        periods = summary.get("periods", {})
        daily = periods.get("day", summary)
        total = daily["total"]["non_whitespace_characters"]
        growth = self.growth.update(summary["date"], total)
        growth_label, growth_color = growth_text(growth)
        period_totals = {
            period: periods.get(period, {}).get("total", {}).get("non_whitespace_characters")
            for period in ("week", "month", "year")
        }
        self.root.title(
            "AI 对话 · 日 {day} · 周 {week} · 月 {month} · 年 {year}".format(
                day=format_count(total),
                week=format_count(period_totals["week"]) if period_totals["week"] is not None else "—",
                month=format_count(period_totals["month"]) if period_totals["month"] is not None else "—",
                year=format_count(period_totals["year"]) if period_totals["year"] is not None else "—",
            )
        )
        self.total_label.configure(text=format_count(total))
        self.growth_label.configure(text=growth_label, fg=growth_color)
        self.user_label.configure(
            text=f"你：{format_count(daily['total']['user']['non_whitespace_characters'])}"
        )
        self.ai_label.configure(
            text=f"AI：{format_count(daily['total']['assistant']['non_whitespace_characters'])}"
        )
        for period in ("week", "month", "year"):
            value = period_totals[period]
            self.period_values[period].configure(
                text=format_count(value) if value is not None else "—",
                fg=TEXT if value is not None else MUTED,
            )
        warning_count = 0
        for platform in PLATFORMS:
            item = daily["platforms"][platform]
            status = item["status"]
            parse_errors = item["parse_errors"]
            if status == "ok":
                values = {}
                for period, short_label in (
                    ("day", "日"),
                    ("week", "周"),
                    ("month", "月"),
                    ("year", "年"),
                ):
                    period_item = periods.get(period, {}).get("platforms", {}).get(platform)
                    value = (
                        period_item.get("total", {}).get("non_whitespace_characters")
                        if isinstance(period_item, dict)
                        else None
                    )
                    values[short_label] = format_count(value) if value is not None else "—"
                self.platform_values[platform].configure(
                    text="日 {日} · 周 {周} · 月 {月} · 年 {年}".format(**values),
                    fg=TEXT,
                )
                status_text = "可用"
                status_color = MUTED
            else:
                self.platform_values[platform].configure(text="—", fg=MUTED)
                status_text = STATUS_TEXT[status]
                status_color = WARNING if status == "unavailable" else MUTED
            if parse_errors:
                warning_count += parse_errors
                status_text = f"{status_text} · {parse_errors} 条解析警告"
                status_color = WARNING
            self.platform_status[platform].configure(text=status_text, fg=status_color)
        self.last_good_at = datetime.now(self.tz)
        self.last_good_date = summary["date"]
        elapsed = time.monotonic() - self.process_started
        warning_text = f" · {warning_count} 条解析警告" if warning_count else ""
        self.status_label.configure(
            text=f"更新于 {self.last_good_at:%H:%M:%S} · 用时 {elapsed:.1f}s{warning_text}",
            fg=WARNING if warning_count else MUTED,
        )

    def _show_failure(self, message: str) -> None:
        suffix = "；上次数据可能已过期" if self.last_good_at else ""
        self.status_label.configure(text=message + suffix, fg=ERROR)

    def _after_refresh(self) -> None:
        if self.closing:
            return
        self.refresh_button.configure(state="normal")
        if self.pending_refresh:
            self.pending_refresh = False
            self.root.after(20, self.request_refresh)
        else:
            self._schedule_next()

    def _schedule_next(self) -> None:
        if not self.closing:
            self.refresh_after = self.root.after(
                int(self.args.refresh_seconds * 1000), self.request_refresh
            )

    def _stop_process(self) -> None:
        self.request_serial += 1
        self.active_request_id = self.request_serial
        process = self.process
        self.process = None
        if process is not None:
            try:
                process.kill()
            except OSError:
                pass
            try:
                process.wait(timeout=2)
            except (OSError, subprocess.TimeoutExpired):
                pass
        if self.output_file is not None:
            self.output_file.close()
            self.output_file = None

    def close(self) -> None:
        if self.closing:
            return
        self.closing = True
        for after_id in (self.poll_after, self.refresh_after, self.clock_after):
            if after_id is not None:
                try:
                    self.root.after_cancel(after_id)
                except tk.TclError:
                    pass
        self._stop_process()
        self.root.destroy()


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--refresh-seconds", type=float, default=10.0)
    parser.add_argument("--timeout-seconds", type=float, default=30.0)
    parser.add_argument("--timezone", default="Asia/Shanghai")
    parser.add_argument("--sources", default="codex,claude,gemini")
    parser.add_argument("--include-agents", action="store_true")
    parser.add_argument("--include-commands", action="store_true")
    parser.add_argument("--gemini-history-mode", choices=("emitted", "retained"), default="emitted")
    parser.add_argument("--codex-root", type=Path)
    parser.add_argument("--claude-root", type=Path)
    parser.add_argument("--claude-desktop-root", type=Path, action="append")
    parser.add_argument("--gemini-root", type=Path)
    parser.add_argument("--no-topmost", action="store_true")
    parser.add_argument("--smoke-test", action="store_true", help="创建并销毁隐藏窗口后退出")
    return parser


def validate_args(parser: argparse.ArgumentParser, args: argparse.Namespace) -> None:
    if not math.isfinite(args.refresh_seconds) or args.refresh_seconds < 3:
        parser.error("--refresh-seconds 不能小于 3")
    if not math.isfinite(args.timeout_seconds) or args.timeout_seconds < 5:
        parser.error("--timeout-seconds 不能小于 5")
    try:
        ZoneInfo(args.timezone)
    except ZoneInfoNotFoundError:
        parser.error(f"未知时区：{args.timezone}")


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    validate_args(parser, args)
    root = tk.Tk()
    if args.smoke_test:
        root.withdraw()
        widget = LiveChatStatsWidget(root, args, auto_start=False)
        root.update_idletasks()
        widget.close()
        print("Tkinter smoke test: OK")
        return 0
    try:
        LiveChatStatsWidget(root, args)
        root.mainloop()
    except Exception as exc:  # pragma: no cover - last-resort GUI error surface
        try:
            messagebox.showerror("AI 对话实时统计", f"小窗启动失败：{exc}")
        except Exception:
            pass
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
