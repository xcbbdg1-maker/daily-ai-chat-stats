#!/usr/bin/env python3
"""Synthetic regression tests for chat_stats.py; no real chat text is read."""

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path
from zoneinfo import ZoneInfo

import chat_stats


def write_jsonl(path: Path, records: list[dict]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        "".join(json.dumps(record, ensure_ascii=False) + "\n" for record in records),
        encoding="utf-8",
    )


class ChatStatsTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tempdir = tempfile.TemporaryDirectory()
        self.base = Path(self.tempdir.name)

    def tearDown(self) -> None:
        self.tempdir.cleanup()

    def test_codex_visible_events_timezone_and_subagent_filter(self) -> None:
        root = self.base / "codex"
        write_jsonl(
            root / "2026" / "08" / "main.jsonl",
            [
                {"type": "session_meta", "payload": {"id": "c-main", "source": "vscode"}},
                {
                    "timestamp": "2026-08-01T16:30:00Z",
                    "type": "event_msg",
                    "payload": {"type": "user_message", "message": "你好 A"},
                },
                {
                    "timestamp": "2026-08-03T00:00:00Z",
                    "type": "event_msg",
                    "payload": {"type": "task_started", "turn_id": "turn-today", "started_at": 1785601800},
                },
                {
                    "timestamp": "2026-08-03T00:01:00Z",
                    "type": "event_msg",
                    "payload": {"type": "agent_message", "phase": "commentary", "message": "过程"},
                },
                {
                    "timestamp": "2026-08-03T00:01:30Z",
                    "type": "event_msg",
                    "payload": {"type": "agent_message", "phase": "final_answer", "message": "回答\r\nOK"},
                },
                {"timestamp": "2026-08-03T00:02:00Z", "type": "event_msg", "payload": {"type": "task_complete"}},
                {
                    "timestamp": "2026-08-01T16:31:00Z",
                    "type": "response_item",
                    "payload": {"type": "message", "role": "assistant", "content": "回答\r\nOK"},
                },
                {
                    "timestamp": "2026-08-01T15:59:00Z",
                    "type": "event_msg",
                    "payload": {"type": "user_message", "message": "昨天"},
                },
                {
                    "timestamp": "2026-08-01T15:59:01Z",
                    "type": "event_msg",
                    "payload": {"type": "task_started", "turn_id": "turn-yesterday", "started_at": 1785599940},
                },
                {"timestamp": "2026-08-01T15:59:02Z", "type": "event_msg", "payload": {"type": "task_complete"}},
            ],
        )
        write_jsonl(
            root / "2026" / "08" / "replay.jsonl",
            [
                {"type": "session_meta", "payload": {"id": "replay", "source": "vscode"}},
                {
                    "timestamp": "2026-08-04T00:00:00Z",
                    "type": "event_msg",
                    "payload": {"type": "user_message", "message": "你好 A"},
                },
                {
                    "timestamp": "2026-08-04T00:00:01Z",
                    "type": "event_msg",
                    "payload": {"type": "task_started", "turn_id": "turn-today", "started_at": 1785601800},
                },
                {
                    "timestamp": "2026-08-04T00:00:02Z",
                    "type": "event_msg",
                    "payload": {"type": "agent_message", "phase": "final_answer", "message": "回答\r\nOK"},
                },
            ],
        )
        write_jsonl(
            root / "2026" / "08" / "agent.jsonl",
            [
                {"type": "session_meta", "payload": {"id": "c-agent", "source": {"subagent": "test"}}},
                {
                    "timestamp": "2026-08-01T17:00:00Z",
                    "type": "event_msg",
                    "payload": {"type": "agent_message", "message": "内部"},
                },
            ],
        )
        write_jsonl(
            root / "2026" / "08" / "agent-string-source.jsonl",
            [
                {"type": "session_meta", "payload": {"id": "agent-string-source", "source": "subagent"}},
                {
                    "timestamp": "2026-08-01T17:00:00Z",
                    "type": "event_msg",
                    "payload": {"type": "agent_message", "message": "内部字符串来源"},
                },
            ],
        )
        result = chat_stats.collect_codex(root, include_agents=False)
        report = chat_stats.summarize([result], chat_stats.date(2026, 8, 2), ZoneInfo("Asia/Shanghai"))
        item = report["platforms"]["codex"]
        self.assertEqual(item["user"]["messages"], 1)
        self.assertEqual(item["user"]["non_whitespace_characters"], 3)
        self.assertEqual(item["assistant"]["messages"], 2)
        self.assertEqual(item["assistant"]["non_whitespace_characters"], 6)
        self.assertEqual(item["total"]["sessions"], 1)

    def test_claude_filters_tools_wrappers_errors_duplicates_and_agents(self) -> None:
        root = self.base / "claude"
        main_records = [
            {
                "type": "user",
                "sessionId": "cl-main",
                "uuid": "u1",
                "timestamp": "2026-08-02T01:00:00Z",
                "message": {"role": "user", "content": "提问 B"},
            },
            {
                "type": "user",
                "sessionId": "cl-main",
                "uuid": "u1",
                "timestamp": "2026-08-02T01:00:00Z",
                "message": {"role": "user", "content": "提问 B"},
            },
            {
                "type": "user",
                "sessionId": "cl-main",
                "uuid": "tool",
                "timestamp": "2026-08-02T01:01:00Z",
                "message": {"role": "user", "content": [{"type": "tool_result", "content": "secret"}]},
            },
            {
                "type": "user",
                "sessionId": "cl-main",
                "uuid": "command",
                "timestamp": "2026-08-02T01:02:00Z",
                "message": {"role": "user", "content": "<command-name>/x</command-name>"},
            },
            {
                "type": "user",
                "sessionId": "cl-main",
                "uuid": "ide-selection",
                "timestamp": "2026-08-02T01:02:30Z",
                "message": {"role": "user", "content": "<ide_selection>injected code</ide_selection>"},
            },
            {
                "type": "user",
                "sessionId": "cl-main",
                "uuid": "u2",
                "timestamp": "2026-08-02T01:03:00Z",
                "message": {
                    "role": "user",
                    "content": "<system-reminder>internal</system-reminder>\n真实问题",
                },
            },
            {
                "type": "assistant",
                "sessionId": "cl-main",
                "uuid": "a1",
                "timestamp": "2026-08-02T01:04:00Z",
                "message": {"id": "api-1", "role": "assistant", "content": [{"type": "text", "text": "答案 C"}]},
            },
            {
                "type": "assistant",
                "sessionId": "cl-main",
                "uuid": "think",
                "timestamp": "2026-08-02T01:04:01Z",
                "message": {"id": "api-1", "role": "assistant", "content": [{"type": "thinking", "thinking": "hidden"}]},
            },
            {
                "type": "assistant",
                "sessionId": "cl-main",
                "uuid": "a2",
                "timestamp": "2026-08-02T01:05:00Z",
                "message": {"id": "api-1", "role": "assistant", "content": [{"type": "text", "text": "继续"}]},
            },
            {
                "type": "assistant",
                "sessionId": "cl-main",
                "uuid": "error",
                "isApiErrorMessage": True,
                "timestamp": "2026-08-02T01:06:00Z",
                "message": {"role": "assistant", "content": [{"type": "text", "text": "API error"}]},
            },
        ]
        write_jsonl(root / "project" / "cl-main.jsonl", main_records)
        write_jsonl(
            root / "project" / "mirror.jsonl",
            [
                {
                    "type": "user",
                    "sessionId": "cl-main",
                    "uuid": "different-u1",
                    "timestamp": "2026-08-02T01:00:00Z",
                    "message": {"role": "user", "content": "提问 B"},
                },
                {
                    "type": "assistant",
                    "sessionId": "cl-main",
                    "uuid": "different-a1",
                    "timestamp": "2026-08-02T01:04:00Z",
                    "message": {"id": "other-api-id", "role": "assistant", "content": [{"type": "text", "text": "答案 C"}]},
                },
            ],
        )
        write_jsonl(
            root / "project" / "cl-main" / "subagents" / "agent.jsonl",
            [
                {
                    "type": "assistant",
                    "sessionId": "cl-main",
                    "uuid": "sub-a",
                    "timestamp": "2026-08-02T01:07:00Z",
                    "message": {"role": "assistant", "content": [{"type": "text", "text": "内部"}]},
                }
            ],
        )
        result = chat_stats.collect_claude(root, include_agents=False, include_commands=False)
        report = chat_stats.summarize([result], chat_stats.date(2026, 8, 2), ZoneInfo("Asia/Shanghai"))
        item = report["platforms"]["claude"]
        self.assertEqual(item["user"]["messages"], 2)
        self.assertEqual(item["user"]["non_whitespace_characters"], 7)
        self.assertEqual(item["assistant"]["messages"], 2)
        self.assertEqual(item["assistant"]["non_whitespace_characters"], 5)

    def test_claude_counts_vscode_human_inputs_and_filters_sdk_injections(self) -> None:
        root = self.base / "claude-vscode"
        records = [
            {
                "type": "user",
                "sessionId": "vscode-main",
                "uuid": "human",
                "promptSource": "sdk",
                "entrypoint": "claude-vscode",
                "origin": {"kind": "human"},
                "timestamp": "2026-08-02T01:00:00Z",
                "message": {
                    "role": "user",
                    "content": [{"type": "text", "text": "vscode human"}],
                },
            },
            {
                "type": "user",
                "sessionId": "vscode-main",
                "uuid": "legacy-human",
                "promptSource": "sdk",
                "entrypoint": "claude-vscode",
                "timestamp": "2026-08-02T01:01:00Z",
                "message": {
                    "role": "user",
                    "content": "<system-reminder>hidden</system-reminder>\nlegacy",
                },
            },
            {
                "type": "user",
                "sessionId": "vscode-main",
                "uuid": "image-human",
                "promptSource": "sdk",
                "entrypoint": "claude-vscode",
                "origin": {"kind": "human"},
                "timestamp": "2026-08-02T01:02:00Z",
                "message": {
                    "role": "user",
                    "content": [
                        {"type": "image", "source": {"data": "attachment-secret"}},
                        {"type": "text", "text": "with image"},
                    ],
                },
            },
            {
                "type": "user",
                "sessionId": "vscode-main",
                "uuid": "notification",
                "promptSource": "sdk",
                "entrypoint": "claude-vscode",
                "origin": {"kind": "task-notification"},
                "timestamp": "2026-08-02T01:03:00Z",
                "message": {"role": "user", "content": "notification-secret"},
            },
            {
                "type": "user",
                "sessionId": "vscode-main",
                "uuid": "other-sdk",
                "promptSource": "sdk",
                "entrypoint": "agent-sdk",
                "origin": {"kind": "human"},
                "timestamp": "2026-08-02T01:04:00Z",
                "message": {"role": "user", "content": "agent-sdk-secret"},
            },
            {
                "type": "user",
                "sessionId": "vscode-main",
                "uuid": "tool-result",
                "promptSource": "sdk",
                "entrypoint": "claude-vscode",
                "origin": {"kind": "human"},
                "timestamp": "2026-08-02T01:05:00Z",
                "message": {
                    "role": "user",
                    "content": [
                        {"type": "tool_result", "content": "tool-secret"},
                        {"type": "text", "text": "tool-text-secret"},
                    ],
                },
            },
            {
                "type": "user",
                "sessionId": "vscode-main",
                "uuid": "ide-plus-human",
                "promptSource": "sdk",
                "entrypoint": "claude-vscode",
                "origin": {"kind": "human"},
                "timestamp": "2026-08-02T01:06:00Z",
                "message": {
                    "role": "user",
                    "content": "<ide_opened_file>ide-secret</ide_opened_file>\nhuman after ide",
                },
            },
            {
                "type": "user",
                "sessionId": "vscode-main",
                "uuid": "pure-ide-event",
                "promptSource": "sdk",
                "entrypoint": "claude-vscode",
                "origin": {"kind": "human"},
                "timestamp": "2026-08-02T01:06:30Z",
                "message": {
                    "role": "user",
                    "content": "<ide_selection>selection-secret</ide_selection>",
                },
            },
            {
                "type": "user",
                "sessionId": "vscode-main",
                "uuid": "sidechain-human",
                "promptSource": "sdk",
                "entrypoint": "claude-vscode",
                "origin": {"kind": "human"},
                "isSidechain": True,
                "timestamp": "2026-08-02T01:07:00Z",
                "message": {"role": "user", "content": "sidechain-secret"},
            },
        ]
        write_jsonl(root / "project" / "vscode-main.jsonl", records)

        result = chat_stats.collect_claude(root, include_agents=False, include_commands=False)
        user_texts = [message.text for message in result.messages if message.role == "user"]
        self.assertCountEqual(
            user_texts,
            ["vscode human", "legacy", "with image", "human after ide"],
        )
        self.assertNotIn("ide-secret", "".join(user_texts))
        self.assertEqual(result.audit["vscode_human_candidates"], 5)
        self.assertEqual(result.audit["vscode_human_messages_included"], 4)
        self.assertEqual(result.audit["sdk_nonhuman_records_excluded"], 2)
        self.assertEqual(result.audit["tool_result_records_excluded"], 1)
        serialized = json.dumps(chat_stats.summarize([result], chat_stats.date(2026, 8, 2), ZoneInfo("Asia/Shanghai")))
        for sentinel in (
            "attachment-secret",
            "notification-secret",
            "agent-sdk-secret",
            "tool-secret",
            "tool-text-secret",
            "ide-secret",
            "selection-secret",
            "sidechain-secret",
        ):
            self.assertNotIn(sentinel, serialized)

        with_agents = chat_stats.collect_claude(root, include_agents=True, include_commands=False)
        self.assertIn("sidechain-secret", [m.text for m in with_agents.messages if m.role == "user"])

    def test_claude_desktop_local_agent_transcripts_are_included_without_audit_mirror(self) -> None:
        code_root = self.base / "missing-claude-code"
        desktop_root = self.base / "Claude" / "local-agent-mode-sessions"
        transcript = (
            desktop_root
            / "org"
            / "profile"
            / "local-session"
            / ".claude"
            / "projects"
            / "project"
            / "desktop.jsonl"
        )
        write_jsonl(
            transcript,
            [
                {
                    "type": "user",
                    "sessionId": "desktop-main",
                    "uuid": "desktop-human",
                    "promptSource": "sdk",
                    "entrypoint": "local-agent",
                    "origin": {"kind": "human"},
                    "timestamp": "2026-08-02T01:00:00Z",
                    "message": {"role": "user", "content": "桌面问题"},
                },
                {
                    "type": "assistant",
                    "sessionId": "desktop-main",
                    "uuid": "desktop-answer",
                    "timestamp": "2026-08-02T01:01:00Z",
                    "message": {
                        "role": "assistant",
                        "content": [{"type": "text", "text": "桌面回答"}],
                    },
                },
                {
                    "type": "user",
                    "sessionId": "desktop-main",
                    "uuid": "desktop-generated",
                    "promptSource": "sdk",
                    "entrypoint": "local-agent",
                    "origin": {"kind": "task-notification"},
                    "timestamp": "2026-08-02T01:02:00Z",
                    "message": {"role": "user", "content": "desktop-generated-secret"},
                },
                {
                    "type": "user",
                    "sessionId": "desktop-main",
                    "uuid": "desktop-tool",
                    "promptSource": "sdk",
                    "entrypoint": "local-agent",
                    "origin": {"kind": "human"},
                    "timestamp": "2026-08-02T01:03:00Z",
                    "message": {
                        "role": "user",
                        "content": [{"type": "tool_result", "content": "desktop-tool-secret"}],
                    },
                },
            ],
        )
        write_jsonl(
            desktop_root / "org" / "profile" / "local-session" / "audit.jsonl",
            [
                {
                    "type": "assistant",
                    "sessionId": "desktop-main",
                    "uuid": "audit-secret",
                    "timestamp": "2026-08-02T01:04:00Z",
                    "message": {"role": "assistant", "content": "desktop-audit-secret"},
                }
            ],
        )

        result = chat_stats.collect_claude(
            code_root,
            include_agents=False,
            include_commands=False,
            desktop_roots=[desktop_root],
        )
        self.assertEqual(result.status, "ok")
        self.assertEqual(result.files_scanned, 1)
        self.assertEqual(result.audit["desktop_local_agent_files_scanned"], 1)
        self.assertEqual(result.audit["desktop_local_agent_human_candidates"], 1)
        self.assertEqual(result.audit["desktop_local_agent_human_messages_included"], 1)
        self.assertEqual(result.audit["sdk_nonhuman_records_excluded"], 1)
        self.assertEqual(result.audit["tool_result_records_excluded"], 1)
        report = chat_stats.summarize(
            [result], chat_stats.date(2026, 8, 2), ZoneInfo("Asia/Shanghai")
        )
        item = report["platforms"]["claude"]
        self.assertEqual(item["user"]["non_whitespace_characters"], 4)
        self.assertEqual(item["assistant"]["non_whitespace_characters"], 4)
        rendered = json.dumps(report, ensure_ascii=False)
        for sentinel in (
            "desktop-generated-secret",
            "desktop-tool-secret",
            "desktop-audit-secret",
        ):
            self.assertNotIn(sentinel, rendered)

    def _write_gemini_fixture(self) -> Path:
        root = self.base / "gemini"
        write_jsonl(
            root / "hash" / "chats" / "session-current.jsonl",
            [
                {"sessionId": "g-main", "kind": "main", "startTime": "2026-08-02T00:00:00Z"},
                {
                    "id": "g1",
                    "timestamp": "2026-08-02T02:00:00Z",
                    "type": "user",
                    "content": [{"text": "问 D plus expanded attachment"}],
                    "displayContent": "问 D",
                },
                {
                    "id": "g-empty-display",
                    "timestamp": "2026-08-02T02:00:30Z",
                    "type": "user",
                    "content": [{"text": "expanded attachment must stay excluded"}],
                    "displayContent": "",
                },
                {
                    "id": "g1",
                    "timestamp": "2026-08-02T02:00:00Z",
                    "type": "user",
                    "content": [{"text": "问 D plus expanded attachment updated"}],
                    "displayContent": "问 D",
                },
                {"id": "g2", "timestamp": "2026-08-02T02:01:00Z", "type": "gemini", "content": [{"text": "答 E"}]},
                {"id": "tool", "timestamp": "2026-08-02T02:02:00Z", "type": "user", "content": [{"functionResponse": {"name": "x"}}]},
                {"id": "g3", "timestamp": "2026-08-02T02:03:00Z", "type": "gemini", "content": "旧答"},
                {"$rewindTo": "g3"},
                {"id": "g4", "timestamp": "2026-08-02T02:04:00Z", "type": "gemini", "content": "新答"},
                {"$set": {"lastUpdated": "2026-08-02T02:05:00Z"}},
            ],
        )
        legacy = {
            "sessionId": "g-legacy",
            "kind": "main",
            "lastUpdated": "2026-08-02T03:02:00Z",
            "messages": [
                {"id": "l1", "timestamp": "2026-08-02T03:00:00Z", "type": "user", "content": "旧问"},
                {"id": "l2", "timestamp": "2026-08-02T03:01:00Z", "type": "gemini", "content": "旧回"},
            ],
        }
        legacy_path = root / "hash" / "chats" / "session-legacy.json"
        legacy_path.parent.mkdir(parents=True, exist_ok=True)
        legacy_path.write_text(json.dumps(legacy, ensure_ascii=False), encoding="utf-8")
        duplicate_legacy = {
            "sessionId": "g-main",
            "kind": "main",
            "lastUpdated": "2026-08-03T00:00:00Z",
            "messages": [{"id": "bad", "timestamp": "2026-08-02T03:00:00Z", "type": "gemini", "content": "不应采用"}],
        }
        (root / "hash" / "chats" / "session-duplicate.json").write_text(
            json.dumps(duplicate_legacy, ensure_ascii=False), encoding="utf-8"
        )
        write_jsonl(
            root / "hash" / "chats" / "parent" / "agent-uuid.jsonl",
            [
                {"sessionId": "g-agent", "kind": "subagent"},
                {"id": "sa", "timestamp": "2026-08-02T04:00:00Z", "type": "gemini", "content": "内部"},
            ],
        )
        return root

    def test_gemini_emitted_replaces_updates_and_includes_rewound_text(self) -> None:
        root = self._write_gemini_fixture()
        result = chat_stats.collect_gemini(root, include_agents=False, history_mode="emitted")
        report = chat_stats.summarize([result], chat_stats.date(2026, 8, 2), ZoneInfo("Asia/Shanghai"))
        item = report["platforms"]["gemini"]
        self.assertEqual(item["user"]["messages"], 2)
        self.assertEqual(item["user"]["non_whitespace_characters"], 4)
        self.assertEqual(item["assistant"]["messages"], 4)
        self.assertEqual(item["assistant"]["non_whitespace_characters"], 8)

        with_agents = chat_stats.collect_gemini(root, include_agents=True, history_mode="emitted")
        with_agents_report = chat_stats.summarize(
            [with_agents], chat_stats.date(2026, 8, 2), ZoneInfo("Asia/Shanghai")
        )["platforms"]["gemini"]
        self.assertEqual(with_agents_report["assistant"]["messages"], 5)
        self.assertEqual(with_agents_report["assistant"]["non_whitespace_characters"], 10)

    def test_gemini_retained_removes_rewound_text(self) -> None:
        root = self._write_gemini_fixture()
        result = chat_stats.collect_gemini(root, include_agents=False, history_mode="retained")
        report = chat_stats.summarize([result], chat_stats.date(2026, 8, 2), ZoneInfo("Asia/Shanghai"))
        item = report["platforms"]["gemini"]
        self.assertEqual(item["assistant"]["messages"], 3)
        self.assertEqual(item["assistant"]["non_whitespace_characters"], 6)

    def test_gemini_unknown_rewind_target_clears_retained_session(self) -> None:
        root = self.base / "gemini-unknown-rewind"
        path = root / "hash" / "chats" / "session-current.jsonl"
        write_jsonl(
            path,
            [
                {"sessionId": "unknown-rewind", "kind": "main"},
                {"id": "u", "timestamp": "2026-08-02T02:00:00Z", "type": "user", "content": "问"},
                {"id": "a", "timestamp": "2026-08-02T02:01:00Z", "type": "gemini", "content": "答"},
                {"$rewindTo": "missing-id"},
            ],
        )
        retained = chat_stats.collect_gemini(root, include_agents=False, history_mode="retained")
        emitted = chat_stats.collect_gemini(root, include_agents=False, history_mode="emitted")
        self.assertEqual(retained.messages, [])
        self.assertEqual(len(emitted.messages), 2)

    def test_missing_source_is_unavailable_not_zero_claim(self) -> None:
        result = chat_stats.collect_gemini(self.base / "missing", False, "emitted")
        report = chat_stats.summarize([result], chat_stats.date(2026, 8, 2), ZoneInfo("Asia/Shanghai"))
        rendered = chat_stats.markdown_report(report)
        self.assertEqual(report["platforms"]["gemini"]["status"], "unavailable")
        self.assertIn("这不等于当日零对话", rendered)

    def test_source_paths_are_private_by_default_and_available_by_opt_in(self) -> None:
        root = str(self.base / "PRIVATE_SENTINEL")
        result = chat_stats.SourceResult("claude", root, "unavailable", 0, 0, [])
        private = chat_stats.summarize(
            [result], chat_stats.date(2026, 8, 2), ZoneInfo("Asia/Shanghai")
        )
        opted_in = chat_stats.summarize(
            [result],
            chat_stats.date(2026, 8, 2),
            ZoneInfo("Asia/Shanghai"),
            include_paths=True,
        )
        self.assertNotIn("root", private["platforms"]["claude"])
        self.assertNotIn("PRIVATE_SENTINEL", json.dumps(private))
        self.assertEqual(opted_in["platforms"]["claude"]["root"], root)
        self.assertNotIn("PRIVATE_SENTINEL", chat_stats.markdown_report(private))

    def test_day_week_month_year_accumulate_to_anchor_date(self) -> None:
        def message(message_id: str, timestamp: str) -> chat_stats.ChatMessage:
            parsed = chat_stats.parse_timestamp(timestamp)
            self.assertIsNotNone(parsed)
            return chat_stats.ChatMessage(
                "codex", "user", "period-session", message_id, parsed, "字"
            )

        result = chat_stats.SourceResult(
            "codex",
            "synthetic",
            "ok",
            1,
            0,
            [
                message("before-year", "2025-12-31T15:30:00Z"),
                message("year-start", "2025-12-31T16:30:00Z"),
                message("before-week", "2026-07-26T04:00:00Z"),
                message("week-start", "2026-07-26T16:30:00Z"),
                message("month-start", "2026-07-31T16:30:00Z"),
                message("today", "2026-08-01T16:30:00Z"),
            ],
        )
        anchor = chat_stats.date(2026, 8, 2)
        timezone = ZoneInfo("Asia/Shanghai")
        summary = chat_stats.summarize_all_periods([result], anchor, timezone)

        self.assertEqual(chat_stats.period_bounds(anchor, "week"), (chat_stats.date(2026, 7, 27), anchor))
        monday = chat_stats.date(2026, 8, 3)
        new_year = chat_stats.date(2026, 1, 1)
        self.assertEqual(chat_stats.period_bounds(monday, "week"), (monday, monday))
        self.assertEqual(
            chat_stats.period_bounds(new_year, "week"),
            (chat_stats.date(2025, 12, 29), new_year),
        )
        self.assertEqual(chat_stats.period_bounds(new_year, "year"), (new_year, new_year))
        self.assertEqual(summary["total"]["non_whitespace_characters"], 1)
        self.assertEqual(summary["periods"]["day"]["total"]["non_whitespace_characters"], 1)
        self.assertEqual(summary["periods"]["week"]["total"]["non_whitespace_characters"], 3)
        self.assertEqual(summary["periods"]["month"]["total"]["non_whitespace_characters"], 2)
        self.assertEqual(summary["periods"]["year"]["total"]["non_whitespace_characters"], 5)
        self.assertEqual(summary["periods"]["month"]["period_start"], "2026-08-01")
        self.assertIn("本年累计", chat_stats.markdown_all_periods(summary))


if __name__ == "__main__":
    unittest.main(verbosity=2)
