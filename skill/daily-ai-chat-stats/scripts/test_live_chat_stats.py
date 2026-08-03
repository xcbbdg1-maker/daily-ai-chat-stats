#!/usr/bin/env python3
"""Headless unit tests for the live AI chat stats widget."""

from __future__ import annotations

import json
import unittest

import live_chat_stats


def sample_summary(total: int = 120) -> dict:
    def empty_platform(status: str) -> dict:
        empty = {"messages": 0, "sessions": 0, "characters": 0, "non_whitespace_characters": 0}
        return {
            "status": status,
            "parse_errors": 0,
            "user": dict(empty),
            "assistant": dict(empty),
            "total": dict(empty),
        }

    return {
        "date": "2026-08-02",
        "timezone": "Asia/Shanghai",
        "platforms": {
            "codex": {
                "status": "ok",
                "root": "SECRET_SENTINEL",
                "parse_errors": 0,
                "user": {"messages": 2, "non_whitespace_characters": 40},
                "assistant": {"messages": 3, "non_whitespace_characters": 80},
                "total": {"messages": 5, "sessions": 1, "non_whitespace_characters": total},
            },
            "claude": empty_platform("empty"),
            "gemini": empty_platform("unavailable"),
        },
        "total": {
            "messages": 5,
            "sessions": 1,
            "characters": total + 10,
            "non_whitespace_characters": total,
            "user": {"messages": 2, "non_whitespace_characters": 40},
            "assistant": {"messages": 3, "non_whitespace_characters": 80},
        },
    }


class LiveChatStatsTests(unittest.TestCase):
    def test_growth_tracker_tracks_previous_open_and_new_day(self) -> None:
        tracker = live_chat_stats.GrowthTracker()
        first = tracker.update("2026-08-02", 100)
        second = tracker.update("2026-08-02", 125)
        unchanged = tracker.update("2026-08-02", 125)
        revised = tracker.update("2026-08-02", 120)
        next_day = tracker.update("2026-08-03", 7)

        self.assertTrue(first.new_day)
        self.assertEqual((second.since_previous, second.since_open), (25, 25))
        self.assertEqual((unchanged.since_previous, unchanged.since_open), (0, 25))
        self.assertEqual((revised.since_previous, revised.since_open), (-5, 20))
        self.assertTrue(next_day.new_day)
        self.assertEqual((next_day.since_previous, next_day.since_open), (0, 0))

    def test_summary_is_whitelisted_and_never_exposes_roots(self) -> None:
        sanitized = live_chat_stats.parse_stats_output(json.dumps(sample_summary()))
        rendered = json.dumps(sanitized, ensure_ascii=False)
        self.assertNotIn("SECRET_SENTINEL", rendered)
        self.assertNotIn("root", sanitized["platforms"]["codex"])
        self.assertEqual(sanitized["total"]["non_whitespace_characters"], 120)
        self.assertEqual(sanitized["platforms"]["gemini"]["status"], "unavailable")
        self.assertEqual(sanitized["periods"]["day"]["total"]["non_whitespace_characters"], 120)

    def test_multi_period_summary_is_sanitized_and_complete(self) -> None:
        payload = sample_summary(10)
        payload["periods"] = {
            "day": sample_summary(10),
            "week": sample_summary(20),
            "month": sample_summary(30),
            "year": sample_summary(40),
        }
        sanitized = live_chat_stats.sanitize_summary(payload)
        self.assertEqual(
            [sanitized["periods"][period]["total"]["non_whitespace_characters"] for period in ("day", "week", "month", "year")],
            [10, 20, 30, 40],
        )
        self.assertNotIn("SECRET_SENTINEL", json.dumps(sanitized, ensure_ascii=False))

        del payload["periods"]["month"]
        with self.assertRaises(ValueError):
            live_chat_stats.sanitize_summary(payload)

    def test_growth_text_marks_positive_and_revision(self) -> None:
        positive, positive_color = live_chat_stats.growth_text(
            live_chat_stats.GrowthResult(15, 40, False)
        )
        revised, revised_color = live_chat_stats.growth_text(
            live_chat_stats.GrowthResult(-5, 35, False)
        )
        self.assertIn("+15", positive)
        self.assertEqual(positive_color, live_chat_stats.POSITIVE)
        self.assertIn("数据修订", revised)
        self.assertEqual(revised_color, live_chat_stats.WARNING)

    def test_backend_command_is_argument_list_with_explicit_date(self) -> None:
        parser = live_chat_stats.build_parser()
        args = parser.parse_args(
            [
                "--sources",
                "codex,gemini",
                "--codex-root",
                "C:/fixture/codex",
                "--claude-desktop-root",
                "C:/fixture/claude-desktop",
                "--include-agents",
            ]
        )
        command = live_chat_stats.build_backend_command(args, "2026-08-02")
        self.assertIsInstance(command, list)
        self.assertIn("2026-08-02", command)
        self.assertIn("--include-agents", command)
        self.assertEqual(command[command.index("--period") + 1], "all")
        self.assertIn("C:\\fixture\\codex", command)
        self.assertIn("--claude-desktop-root", command)
        self.assertIn("C:\\fixture\\claude-desktop", command)
        self.assertTrue(command[1].endswith("chat_stats.py"))

    def test_bad_json_and_missing_date_are_rejected(self) -> None:
        with self.assertRaises(ValueError):
            live_chat_stats.parse_stats_output("not-json")
        with self.assertRaises(ValueError):
            live_chat_stats.sanitize_summary({"platforms": {}})

    def test_invalid_metrics_and_unknown_status_are_not_misreported(self) -> None:
        payload = sample_summary()
        payload["total"]["non_whitespace_characters"] = -1
        with self.assertRaises(ValueError):
            live_chat_stats.sanitize_summary(payload)

        payload = sample_summary()
        payload["platforms"]["gemini"]["status"] = "future-partial-state"
        sanitized = live_chat_stats.sanitize_summary(payload)
        self.assertEqual(sanitized["platforms"]["gemini"]["status"], "unknown")


if __name__ == "__main__":
    unittest.main(verbosity=2)
