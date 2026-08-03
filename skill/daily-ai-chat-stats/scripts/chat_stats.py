#!/usr/bin/env python3
"""Count visible daily chat text in Codex, Claude Code, and Gemini CLI logs."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import sys
from collections import OrderedDict
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Iterable
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError


PLATFORMS = ("codex", "claude", "gemini")
COMMAND_PREFIXES = (
    "<command-name>",
    "<command-message>",
    "<command-args>",
    "<local-command-",
)
GENERATED_USER_PREFIXES = (
    "<ide_opened_file>",
    "<ide_selection>",
    "<task-notification>",
)
LEADING_SYSTEM_REMINDER = re.compile(
    r"^\s*<system-reminder>.*?</system-reminder>\s*", re.DOTALL
)
LEADING_IDE_CONTEXT = re.compile(
    r"^\s*<(ide_opened_file|ide_selection)>.*?</\1>\s*", re.DOTALL
)


@dataclass(frozen=True)
class ChatMessage:
    platform: str
    role: str
    session_id: str
    message_id: str
    timestamp: datetime
    text: str


@dataclass
class SourceResult:
    platform: str
    root: str
    status: str
    files_scanned: int
    parse_errors: int
    messages: list[ChatMessage]
    audit: dict[str, int] = field(default_factory=dict)


def normalize_text(value: str) -> str:
    return value.replace("\r\n", "\n").replace("\r", "\n")


def text_hash(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def parse_timestamp(value: Any) -> datetime | None:
    if isinstance(value, (int, float)):
        seconds = float(value) / 1000 if abs(float(value)) > 10_000_000_000 else float(value)
        try:
            return datetime.fromtimestamp(seconds, timezone.utc)
        except (OverflowError, OSError, ValueError):
            return None
    if not isinstance(value, str) or not value.strip():
        return None
    raw = value.strip()
    if raw.endswith("Z"):
        raw = raw[:-1] + "+00:00"
    try:
        parsed = datetime.fromisoformat(raw)
    except ValueError:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc)


def extract_text_parts(value: Any, *, require_text_type: bool = False) -> str:
    if isinstance(value, str):
        return value
    if not isinstance(value, list):
        return ""
    chunks: list[str] = []
    for part in value:
        if isinstance(part, str):
            chunks.append(part)
            continue
        if not isinstance(part, dict):
            continue
        if require_text_type and part.get("type") != "text":
            continue
        text = part.get("text")
        if isinstance(text, str):
            chunks.append(text)
    return "".join(chunks)


def is_command_text(text: str) -> bool:
    stripped = text.lstrip()
    return stripped.startswith(COMMAND_PREFIXES) or stripped.startswith("/")


def clean_claude_user_text(text: str) -> str:
    previous = None
    while previous != text:
        previous = text
        text = LEADING_SYSTEM_REMINDER.sub("", text, count=1)
        text = LEADING_IDE_CONTEXT.sub("", text, count=1)
    return text


def is_claude_vscode_human_input(record: dict[str, Any]) -> bool:
    """Accept only human-visible SDK prompts emitted by the VS Code extension."""
    return claude_sdk_human_source(record) == "vscode"


def claude_sdk_human_source(record: dict[str, Any]) -> str | None:
    """Classify genuine human SDK prompts from supported Claude clients."""
    if record.get("promptSource") != "sdk":
        return None
    entrypoint = record.get("entrypoint")
    origin = record.get("origin")
    if entrypoint == "claude-vscode":
        if origin is None:
            # Older extension records predate the explicit origin marker. Generated
            # IDE/task records are still removed by the content filters below.
            return "vscode"
        if isinstance(origin, dict) and origin.get("kind") == "human":
            return "vscode"
        return None
    if (
        entrypoint == "local-agent"
        and isinstance(origin, dict)
        and origin.get("kind") == "human"
    ):
        return "desktop_local_agent"
    return None


def default_claude_desktop_roots() -> list[Path]:
    """Find Claude Desktop local-agent transcript roots without reading chat text."""
    candidates: list[Path] = []
    appdata = os.environ.get("APPDATA")
    if appdata:
        candidates.append(Path(appdata) / "Claude" / "local-agent-mode-sessions")
    localappdata = os.environ.get("LOCALAPPDATA")
    if localappdata:
        packages = Path(localappdata) / "Packages"
        if packages.is_dir():
            candidates.extend(
                package / "LocalCache" / "Roaming" / "Claude" / "local-agent-mode-sessions"
                for package in packages.glob("Claude_*")
            )
    roots: list[Path] = []
    seen: set[str] = set()
    for candidate in candidates:
        key = os.path.normcase(str(candidate.resolve(strict=False)))
        if key not in seen and candidate.is_dir():
            seen.add(key)
            roots.append(candidate)
    return roots


def claude_desktop_transcript_files(root: Path) -> list[Path]:
    """Return Desktop local-agent transcripts, excluding audit/event mirrors."""
    files: list[Path] = []
    if not root.is_dir():
        return files
    for path in root.rglob("*.jsonl"):
        lowered = tuple(part.lower() for part in path.parts)
        if any(
            part == ".claude"
            and index + 1 < len(lowered)
            and lowered[index + 1] == "projects"
            for index, part in enumerate(lowered)
        ):
            files.append(path)
    return sorted(files)


def default_gemini_root() -> Path:
    gemini_cli_home = os.environ.get("GEMINI_CLI_HOME")
    if gemini_cli_home:
        return Path(gemini_cli_home).expanduser() / ".gemini" / "tmp"
    return Path.home() / ".gemini" / "tmp"


def contains_subagent_marker(value: Any) -> bool:
    if isinstance(value, str):
        return "subagent" in value.lower()
    if isinstance(value, dict):
        return any(
            "subagent" in str(key).lower() or contains_subagent_marker(item)
            for key, item in value.items()
        )
    if isinstance(value, (list, tuple)):
        return any(contains_subagent_marker(item) for item in value)
    return False


def read_json_lines(path: Path) -> tuple[list[dict[str, Any]], int]:
    records: list[dict[str, Any]] = []
    errors = 0
    try:
        with path.open("r", encoding="utf-8-sig", errors="replace") as handle:
            for line in handle:
                if not line.strip():
                    continue
                try:
                    record = json.loads(line)
                except json.JSONDecodeError:
                    errors += 1
                    continue
                if isinstance(record, dict):
                    records.append(record)
                else:
                    errors += 1
    except OSError:
        errors += 1
    return records, errors


def collect_codex(root: Path, include_agents: bool) -> SourceResult:
    if not root.exists():
        return SourceResult("codex", str(root), "unavailable", 0, 0, [])
    files = sorted(root.rglob("*.jsonl"))
    if not files:
        return SourceResult("codex", str(root), "empty", 0, 0, [])

    messages: list[ChatMessage] = []
    seen: dict[tuple[str, str], str] = {}
    errors = 0
    audit = {
        "unpaired_user_events": 0,
        "unpaired_assistant_events": 0,
        "conflicting_replays": 0,
        "attachments_excluded": 0,
    }

    def add_message(
        role: str,
        session_id: str,
        message_id: str,
        timestamp: datetime | None,
        text: Any,
    ) -> None:
        nonlocal errors
        if not isinstance(text, str) or not text.strip():
            return
        if timestamp is None:
            errors += 1
            return
        normalized = normalize_text(text)
        digest = text_hash(normalized)
        key = (role, message_id)
        previous = seen.get(key)
        if previous == digest:
            return
        if previous is not None:
            audit["conflicting_replays"] += 1
            return
        seen[key] = digest
        messages.append(ChatMessage("codex", role, session_id, message_id, timestamp, normalized))

    for path in files:
        if not include_agents and any(part.lower() == "subagents" for part in path.parts):
            continue
        records, record_errors = read_json_lines(path)
        errors += record_errors
        metadata: list[dict[str, Any]] = []
        for record in records:
            if record.get("type") == "session_meta" and isinstance(record.get("payload"), dict):
                metadata.append(record["payload"])
        canonical = next(
            (
                payload
                for payload in metadata
                if payload.get("id") and path.stem.lower().endswith(str(payload["id"]).lower())
            ),
            metadata[0] if metadata else {},
        )
        session_id = str(canonical.get("id") or path.stem)
        source = canonical.get("source")
        is_subagent = bool(
            canonical.get("thread_source") == "subagent"
            or canonical.get("agent_path")
            or canonical.get("parent_thread_id")
            or contains_subagent_marker(source)
        )
        if is_subagent and not include_agents:
            continue

        pending_user: tuple[str, datetime | None, int] | None = None
        active_turn_id = ""
        active_turn_time: datetime | None = None
        assistant_occurrences: dict[tuple[str, str], int] = {}
        for event_index, record in enumerate(records):
            if record.get("type") != "event_msg":
                continue
            payload = record.get("payload")
            if not isinstance(payload, dict):
                continue
            event_type = payload.get("type")
            if event_type == "user_message":
                if pending_user is not None:
                    old_text, old_time, old_index = pending_user
                    audit["unpaired_user_events"] += 1
                    add_message(
                        "user",
                        session_id,
                        f"fallback:{session_id}:user:{old_index}",
                        old_time,
                        old_text,
                    )
                for attachment_key in ("images", "local_images", "audio", "text_elements"):
                    attachment_value = payload.get(attachment_key)
                    if isinstance(attachment_value, list):
                        audit["attachments_excluded"] += len(attachment_value)
                pending_user = (
                    str(payload.get("message") or ""),
                    parse_timestamp(record.get("timestamp") or payload.get("timestamp")),
                    event_index,
                )
                continue
            if event_type == "task_started":
                active_turn_id = str(payload.get("turn_id") or "")
                active_turn_time = parse_timestamp(payload.get("started_at")) or parse_timestamp(
                    record.get("timestamp")
                )
                assistant_occurrences = {}
                if pending_user is not None:
                    user_text, fallback_time, old_index = pending_user
                    message_id = active_turn_id or f"fallback:{session_id}:user:{old_index}"
                    if not active_turn_id:
                        audit["unpaired_user_events"] += 1
                    add_message(
                        "user",
                        session_id,
                        message_id,
                        active_turn_time or fallback_time,
                        user_text,
                    )
                    pending_user = None
                continue
            if event_type == "agent_message":
                phase = str(payload.get("phase") or "visible")
                if phase not in {"commentary", "final_answer", "visible"}:
                    continue
                if active_turn_id:
                    message_text = str(payload.get("message") or "")
                    message_digest = text_hash(normalize_text(message_text))
                    occurrence_key = (phase, message_digest)
                    occurrence = assistant_occurrences.get(occurrence_key, 0)
                    assistant_occurrences[occurrence_key] = occurrence + 1
                    message_id = (
                        f"{active_turn_id}:assistant:{phase}:{message_digest[:16]}:{occurrence}"
                    )
                    timestamp = active_turn_time
                else:
                    audit["unpaired_assistant_events"] += 1
                    message_id = f"fallback:{session_id}:assistant:{event_index}:{phase}"
                    timestamp = parse_timestamp(record.get("timestamp") or payload.get("timestamp"))
                add_message(
                    "assistant",
                    session_id,
                    message_id,
                    timestamp,
                    payload.get("message"),
                )
                continue
            if event_type in {"task_complete", "turn_aborted"}:
                active_turn_id = ""
                active_turn_time = None
                assistant_occurrences = {}

        if pending_user is not None:
            user_text, fallback_time, old_index = pending_user
            audit["unpaired_user_events"] += 1
            add_message(
                "user",
                session_id,
                f"fallback:{session_id}:user:{old_index}",
                fallback_time,
                user_text,
            )

    return SourceResult("codex", str(root), "ok", len(files), errors, messages, audit)


def collect_claude(
    root: Path,
    include_agents: bool,
    include_commands: bool,
    desktop_roots: Iterable[Path] = (),
) -> SourceResult:
    source_roots = [root, *desktop_roots]
    root_files = sorted(root.rglob("*.jsonl")) if root.is_dir() else []
    desktop_files: list[Path] = []
    for desktop_root in desktop_roots:
        desktop_files.extend(claude_desktop_transcript_files(desktop_root))
    files = sorted({*root_files, *desktop_files})
    root_label = ";".join(str(item) for item in source_roots)
    if not any(item.exists() for item in source_roots):
        return SourceResult("claude", root_label, "unavailable", 0, 0, [])
    if not files:
        return SourceResult("claude", root_label, "empty", 0, 0, [])

    messages: list[ChatMessage] = []
    seen: set[tuple[str, str, str, str]] = set()
    seen_visible: set[tuple[str, str, str, str]] = set()
    errors = 0
    audit = {
        "vscode_human_candidates": 0,
        "vscode_human_messages_included": 0,
        "desktop_local_agent_files_scanned": len(set(desktop_files)),
        "desktop_local_agent_human_candidates": 0,
        "desktop_local_agent_human_messages_included": 0,
        "sdk_nonhuman_records_excluded": 0,
        "tool_result_records_excluded": 0,
    }
    for path in files:
        if not include_agents and any(part.lower() == "subagents" for part in path.parts):
            continue
        records, record_errors = read_json_lines(path)
        errors += record_errors
        for record in records:
            record_type = record.get("type")
            if record_type not in {"user", "assistant"}:
                continue
            if record.get("isMeta") is True:
                continue
            if record.get("isCompactSummary") is True:
                continue
            if record.get("isApiErrorMessage") is True:
                continue
            if record.get("isSidechain") is True and not include_agents:
                continue
            message = record.get("message")
            if not isinstance(message, dict):
                continue
            expected_role = "user" if record_type == "user" else "assistant"
            if message.get("role") not in {None, expected_role}:
                continue
            content = message.get("content")
            if expected_role == "user" and isinstance(content, list) and any(
                isinstance(part, dict) and part.get("type") == "tool_result"
                for part in content
            ):
                audit["tool_result_records_excluded"] += 1
                continue
            sdk_human_source = None
            if expected_role == "user" and record.get("promptSource") == "sdk":
                sdk_human_source = claude_sdk_human_source(record)
                if sdk_human_source is None:
                    audit["sdk_nonhuman_records_excluded"] += 1
                    continue
                audit[f"{sdk_human_source}_human_candidates"] += 1
            text = extract_text_parts(
                content, require_text_type=isinstance(content, list)
            )
            text = normalize_text(text)
            if expected_role == "user":
                text = clean_claude_user_text(text)
            if not text.strip():
                continue
            if expected_role == "user" and text.lstrip().startswith(GENERATED_USER_PREFIXES):
                continue
            if expected_role == "user" and not include_commands and is_command_text(text):
                continue
            timestamp = parse_timestamp(record.get("timestamp"))
            if timestamp is None:
                errors += 1
                continue
            session_id = str(record.get("sessionId") or path.stem)
            digest = text_hash(text)
            raw_id = record.get("uuid") or record.get("promptId")
            message_id = str(raw_id or f"{timestamp.isoformat()}:{digest[:16]}")
            key = (session_id, expected_role, message_id, "")
            visible_key = (session_id, expected_role, timestamp.isoformat(), digest)
            if key in seen or visible_key in seen_visible:
                continue
            seen.add(key)
            seen_visible.add(visible_key)
            messages.append(
                ChatMessage("claude", expected_role, session_id, message_id, timestamp, text)
            )
            if sdk_human_source is not None:
                audit[f"{sdk_human_source}_human_messages_included"] += 1

    return SourceResult("claude", root_label, "ok", len(files), errors, messages, audit)


@dataclass
class GeminiSession:
    session_id: str
    kind: str
    last_updated: datetime | None
    messages: list[dict[str, Any]]
    suffix: str
    nested: bool
    errors: int = 0


def _gemini_message_id(message: dict[str, Any], index: int) -> str:
    raw = message.get("id")
    if raw is not None:
        return str(raw)
    stamp = str(message.get("timestamp") or "")
    payload = json.dumps(message, ensure_ascii=False, sort_keys=True, default=str)
    return f"legacy:{index}:{stamp}:{text_hash(payload)[:16]}"


def _gemini_set_messages(value: Any) -> list[dict[str, Any]] | None:
    if not isinstance(value, dict) or "$set" not in value:
        return None
    setting = value.get("$set")
    if not isinstance(setting, dict) or "messages" not in setting:
        return None
    messages = setting.get("messages")
    if not isinstance(messages, list):
        return []
    return [item for item in messages if isinstance(item, dict)]


def parse_gemini_jsonl(path: Path, history_mode: str) -> GeminiSession:
    records, errors = read_json_lines(path)
    metadata: dict[str, Any] = {}
    emitted: OrderedDict[str, dict[str, Any]] = OrderedDict()
    retained: OrderedDict[str, dict[str, Any]] = OrderedDict()

    for record in records:
        set_messages = _gemini_set_messages(record)
        if set_messages is not None:
            retained.clear()
            for index, message in enumerate(set_messages):
                message_id = _gemini_message_id(message, index)
                retained[message_id] = message
                emitted[message_id] = message
            setting = record.get("$set")
            if isinstance(setting, dict):
                metadata.update({k: v for k, v in setting.items() if k != "messages"})
            continue
        if "$set" in record:
            setting = record.get("$set")
            if isinstance(setting, dict):
                metadata.update(setting)
            continue
        if "$rewindTo" in record:
            rewind = record.get("$rewindTo")
            if isinstance(rewind, dict):
                target = rewind.get("id") or rewind.get("messageId")
            else:
                target = rewind
            target = str(target) if target is not None else ""
            keys = list(retained)
            if target in retained:
                start = keys.index(target)
                for key in keys[start:]:
                    retained.pop(key, None)
            else:
                retained.clear()
            continue
        if record.get("type") in {"user", "gemini", "info", "error", "warning"}:
            message_id = _gemini_message_id(record, len(emitted))
            emitted[message_id] = record
            retained[message_id] = record
            continue
        metadata.update(record)

    chosen = emitted if history_mode == "emitted" else retained
    session_id = str(metadata.get("sessionId") or path.stem)
    return GeminiSession(
        session_id=session_id,
        kind=str(metadata.get("kind") or "main"),
        last_updated=parse_timestamp(metadata.get("lastUpdated")),
        messages=list(chosen.values()),
        suffix=".jsonl",
        nested=_is_nested_gemini_session(path),
        errors=errors,
    )


def parse_gemini_json(path: Path) -> GeminiSession:
    errors = 0
    data: dict[str, Any] = {}
    try:
        loaded = json.loads(path.read_text(encoding="utf-8-sig", errors="replace"))
        if isinstance(loaded, dict):
            data = loaded
        else:
            errors += 1
    except (OSError, json.JSONDecodeError):
        errors += 1
    raw_messages = data.get("messages")
    messages = [item for item in raw_messages if isinstance(item, dict)] if isinstance(raw_messages, list) else []
    return GeminiSession(
        session_id=str(data.get("sessionId") or path.stem),
        kind=str(data.get("kind") or "main"),
        last_updated=parse_timestamp(data.get("lastUpdated")),
        messages=messages,
        suffix=".json",
        nested=_is_nested_gemini_session(path),
        errors=errors,
    )


def _is_nested_gemini_session(path: Path) -> bool:
    lowered = [part.lower() for part in path.parts]
    try:
        chats_index = len(lowered) - 1 - lowered[::-1].index("chats")
    except ValueError:
        return False
    return len(path.parts) - chats_index - 1 > 1


def _is_gemini_session_candidate(path: Path) -> bool:
    if not path.is_file() or path.suffix.lower() not in {".json", ".jsonl"}:
        return False
    lowered = [part.lower() for part in path.parts]
    try:
        chats_index = len(lowered) - 1 - lowered[::-1].index("chats")
    except ValueError:
        return False
    relative_depth = len(path.parts) - chats_index - 1
    if relative_depth == 1:
        return path.name.lower().startswith("session-")
    if relative_depth == 2:
        return path.suffix.lower() == ".jsonl"
    return False


def _prefer_gemini_session(current: GeminiSession, candidate: GeminiSession) -> GeminiSession:
    if current.suffix != candidate.suffix:
        return candidate if candidate.suffix == ".jsonl" else current
    current_time = current.last_updated or datetime.min.replace(tzinfo=timezone.utc)
    candidate_time = candidate.last_updated or datetime.min.replace(tzinfo=timezone.utc)
    return candidate if candidate_time >= current_time else current


def collect_gemini(root: Path, include_agents: bool, history_mode: str) -> SourceResult:
    if not root.exists():
        return SourceResult("gemini", str(root), "unavailable", 0, 0, [])
    files = sorted(path for path in root.rglob("*") if _is_gemini_session_candidate(path))
    if not files:
        return SourceResult("gemini", str(root), "empty", 0, 0, [])

    sessions: dict[str, GeminiSession] = {}
    errors = 0
    for path in files:
        parsed = parse_gemini_jsonl(path, history_mode) if path.suffix.lower() == ".jsonl" else parse_gemini_json(path)
        errors += parsed.errors
        existing = sessions.get(parsed.session_id)
        sessions[parsed.session_id] = parsed if existing is None else _prefer_gemini_session(existing, parsed)

    messages: list[ChatMessage] = []
    seen: set[tuple[str, str, str, str]] = set()
    for session in sessions.values():
        if session.nested and session.kind.lower() != "subagent":
            continue
        if not include_agents and (session.kind.lower() == "subagent" or session.nested):
            continue
        for index, message in enumerate(session.messages):
            message_type = message.get("type")
            if message_type == "user":
                role = "user"
                if "displayContent" in message:
                    text = extract_text_parts(message.get("displayContent"))
                else:
                    text = extract_text_parts(message.get("content"))
            elif message_type == "gemini":
                role = "assistant"
                text = extract_text_parts(message.get("content"))
            else:
                continue
            text = normalize_text(text)
            if not text.strip():
                continue
            timestamp = parse_timestamp(message.get("timestamp"))
            if timestamp is None:
                errors += 1
                continue
            message_id = _gemini_message_id(message, index)
            digest = text_hash(text)
            key = (session.session_id, role, message_id, digest)
            if key in seen:
                continue
            seen.add(key)
            messages.append(
                ChatMessage("gemini", role, session.session_id, message_id, timestamp, text)
            )

    return SourceResult("gemini", str(root), "ok", len(files), errors, messages)


def cjk_count(text: str) -> int:
    return sum(
        1
        for char in text
        if "\u3400" <= char <= "\u4dbf"
        or "\u4e00" <= char <= "\u9fff"
        or "\uf900" <= char <= "\ufaff"
    )


def text_metrics(texts: Iterable[str]) -> dict[str, int]:
    values = list(texts)
    return {
        "characters": sum(len(text) for text in values),
        "non_whitespace_characters": sum(sum(not char.isspace() for char in text) for text in values),
        "cjk_characters": sum(cjk_count(text) for text in values),
        "latin_words": sum(len(re.findall(r"[A-Za-z]+(?:['’-][A-Za-z]+)*", text)) for text in values),
    }


def period_bounds(target_date: date, period: str) -> tuple[date, date]:
    if period == "day":
        return target_date, target_date
    if period == "week":
        return target_date - timedelta(days=target_date.weekday()), target_date
    if period == "month":
        return target_date.replace(day=1), target_date
    if period == "year":
        return target_date.replace(month=1, day=1), target_date
    raise ValueError(f"未知累计周期：{period}")


def summarize(
    results: list[SourceResult],
    target_date: date,
    target_tz: ZoneInfo,
    period: str = "day",
    include_paths: bool = False,
) -> dict[str, Any]:
    period_start, period_end = period_bounds(target_date, period)
    output: dict[str, Any] = {
        "date": target_date.isoformat(),
        "period": period,
        "period_start": period_start.isoformat(),
        "period_end": period_end.isoformat(),
        "timezone": str(target_tz),
        "definition": "visible non-whitespace Unicode characters",
        "platforms": {},
    }
    all_messages: list[ChatMessage] = []
    for result in results:
        dated = [
            message
            for message in result.messages
            if period_start <= message.timestamp.astimezone(target_tz).date() <= period_end
        ]
        all_messages.extend(dated)
        roles: dict[str, Any] = {}
        for role in ("user", "assistant"):
            selected = [message for message in dated if message.role == role]
            roles[role] = {
                "messages": len(selected),
                "sessions": len({message.session_id for message in selected}),
                **text_metrics(message.text for message in selected),
            }
        platform_total = {
            "messages": len(dated),
            "sessions": len({message.session_id for message in dated}),
            **text_metrics(message.text for message in dated),
        }
        platform_output = {
            "status": result.status,
            "files_scanned": result.files_scanned,
            "parse_errors": result.parse_errors,
            "audit": result.audit,
            "user": roles["user"],
            "assistant": roles["assistant"],
            "total": platform_total,
        }
        if include_paths:
            platform_output["root"] = result.root
        output["platforms"][result.platform] = platform_output

    output["total"] = {
        "messages": len(all_messages),
        "sessions": len({(message.platform, message.session_id) for message in all_messages}),
        **text_metrics(message.text for message in all_messages),
    }
    output["total"]["user"] = {
        "messages": sum(message.role == "user" for message in all_messages),
        **text_metrics(message.text for message in all_messages if message.role == "user"),
    }
    output["total"]["assistant"] = {
        "messages": sum(message.role == "assistant" for message in all_messages),
        **text_metrics(message.text for message in all_messages if message.role == "assistant"),
    }
    return output


def summarize_all_periods(
    results: list[SourceResult],
    target_date: date,
    target_tz: ZoneInfo,
    include_paths: bool = False,
) -> dict[str, Any]:
    periods = {
        period: summarize(results, target_date, target_tz, period, include_paths)
        for period in ("day", "week", "month", "year")
    }
    daily = periods["day"]
    return {
        "date": daily["date"],
        "anchor_date": daily["date"],
        "period": "all",
        "timezone": daily["timezone"],
        "definition": daily["definition"],
        "platforms": daily["platforms"],
        "total": daily["total"],
        "periods": periods,
    }


def markdown_report(summary: dict[str, Any]) -> str:
    period_labels = {"day": "当日", "week": "周累计", "month": "月累计", "year": "年累计"}
    lines = [
        "# 每日 AI 对话统计" if summary.get("period", "day") == "day" else "# AI 对话累计统计",
        "",
        f"- 口径：{period_labels.get(summary.get('period'), summary.get('period', 'day'))}",
        f"- 范围：{summary.get('period_start', summary['date'])} 至 {summary.get('period_end', summary['date'])}",
        f"- 时区：{summary['timezone']}",
        "- 对话字数口径：人类可见文本的非空白 Unicode 字符数",
        "",
        "| 平台 | 状态 | 你的消息 | 你的字数 | AI 消息 | AI 字数 | 合计字数 | 会话 |",
        "|---|---:|---:|---:|---:|---:|---:|---:|",
    ]
    status_labels = {"ok": "可用", "empty": "无日志", "unavailable": "不可用"}
    for platform in PLATFORMS:
        if platform not in summary["platforms"]:
            continue
        item = summary["platforms"][platform]
        lines.append(
            "| {platform} | {status} | {um:,} | {uc:,} | {am:,} | {ac:,} | {tc:,} | {sessions:,} |".format(
                platform=platform.capitalize(),
                status=status_labels.get(item["status"], item["status"]),
                um=item["user"]["messages"],
                uc=item["user"]["non_whitespace_characters"],
                am=item["assistant"]["messages"],
                ac=item["assistant"]["non_whitespace_characters"],
                tc=item["total"]["non_whitespace_characters"],
                sessions=item["total"]["sessions"],
            )
        )
    total = summary["total"]
    lines.extend(
        [
            "",
            f"**总计：{total['non_whitespace_characters']:,} 个非空白字符**（含空格与换行共 {total['characters']:,} 个字符，{total['messages']:,} 条消息，{total['sessions']:,} 个会话）。",
            "",
        ]
    )
    warnings: list[str] = []
    for platform, item in summary["platforms"].items():
        if item["status"] == "unavailable":
            location = f" `{item['root']}`" if item.get("root") else ""
            warnings.append(
                f"{platform.capitalize()}：未找到本地目录{location}，这不等于当日零对话。"
            )
        elif item["status"] == "empty":
            warnings.append(f"{platform.capitalize()}：目录存在，但未找到支持的会话日志。")
        if item["parse_errors"]:
            warnings.append(f"{platform.capitalize()}：跳过 {item['parse_errors']} 条无法解析的记录。")
        audit_labels = {
            "unpaired_user_events": "条用户事件无法关联 turn，已按事件时间纳入",
            "unpaired_assistant_events": "条 AI 事件无法关联 turn，已按事件时间纳入",
            "conflicting_replays": "条 replay 与原记录正文冲突，已保留首条",
        }
        for audit_key, label in audit_labels.items():
            if item.get("audit", {}).get(audit_key):
                warnings.append(
                    f"{platform.capitalize()}：全量日志中有 {item['audit'][audit_key]} {label}。"
                )
    if warnings:
        lines.append("注意：")
        lines.extend(f"- {warning}" for warning in warnings)
        lines.append("")
    lines.append("隐私：只读取本地日志并输出汇总数字，不回显对话正文。")
    return "\n".join(lines)


def markdown_all_periods(summary: dict[str, Any]) -> str:
    labels = {"day": "今日", "week": "本周累计", "month": "本月累计", "year": "本年累计"}
    lines = [
        "# AI 对话多周期累计统计",
        "",
        f"- 锚点日期：{summary['date']}",
        f"- 时区：{summary['timezone']}",
        "- 周从周一开始；周/月/年均累计至锚点日期",
        "",
        "| 周期 | 范围 | 你的字数 | AI 字数 | 合计字数 | 消息 |",
        "|---|---|---:|---:|---:|---:|",
    ]
    for period in ("day", "week", "month", "year"):
        item = summary["periods"][period]
        lines.append(
            f"| {labels[period]} | {item['period_start']} 至 {item['period_end']} | "
            f"{item['total']['user']['non_whitespace_characters']:,} | "
            f"{item['total']['assistant']['non_whitespace_characters']:,} | "
            f"{item['total']['non_whitespace_characters']:,} | {item['total']['messages']:,} |"
        )
    lines.extend(
        [
            "",
            "## 今日平台明细",
            "",
            *markdown_report(summary["periods"]["day"]).splitlines()[6:],
        ]
    )
    return "\n".join(lines)


def parse_sources(value: str) -> list[str]:
    selected = [part.strip().lower() for part in value.split(",") if part.strip()]
    invalid = sorted(set(selected) - set(PLATFORMS))
    if invalid:
        raise argparse.ArgumentTypeError(f"未知平台：{', '.join(invalid)}")
    if not selected:
        raise argparse.ArgumentTypeError("至少选择一个平台")
    return list(dict.fromkeys(selected))


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--date", help="统计日期，格式 YYYY-MM-DD；默认是指定时区的今天")
    parser.add_argument("--timezone", default="Asia/Shanghai", help="IANA 时区，默认 Asia/Shanghai")
    parser.add_argument(
        "--period",
        choices=("day", "week", "month", "year", "all"),
        default="day",
        help="累计周期；week 从周一开始，all 一次输出全部周期",
    )
    parser.add_argument("--sources", type=parse_sources, default=list(PLATFORMS), help="逗号分隔的平台")
    parser.add_argument("--format", choices=("markdown", "json"), default="markdown")
    parser.add_argument("--output", type=Path, help="输出文件；默认写到标准输出")
    parser.add_argument(
        "--include-paths",
        action="store_true",
        help="在报告中包含本地日志根目录；默认省略以保护隐私",
    )
    parser.add_argument("--include-agents", action="store_true", help="包含子代理内部对话")
    parser.add_argument("--include-commands", action="store_true", help="包含 Claude 命令与回显")
    parser.add_argument("--gemini-history-mode", choices=("emitted", "retained"), default="emitted")
    parser.add_argument("--codex-root", type=Path, default=Path.home() / ".codex" / "sessions")
    parser.add_argument("--claude-root", type=Path, default=Path.home() / ".claude" / "projects")
    parser.add_argument(
        "--claude-desktop-root",
        type=Path,
        action="append",
        help="Claude Desktop local-agent-mode-sessions 根目录；可重复传入",
    )
    parser.add_argument("--gemini-root", type=Path, default=default_gemini_root())
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        target_tz = ZoneInfo(args.timezone)
    except ZoneInfoNotFoundError:
        parser.error(f"未知时区：{args.timezone}")
    try:
        target_date = date.fromisoformat(args.date) if args.date else datetime.now(target_tz).date()
    except ValueError:
        parser.error("--date 必须使用 YYYY-MM-DD 格式")

    collectors = {
        "codex": lambda: collect_codex(args.codex_root, args.include_agents),
        "claude": lambda: collect_claude(
            args.claude_root,
            args.include_agents,
            args.include_commands,
            args.claude_desktop_root
            if args.claude_desktop_root is not None
            else default_claude_desktop_roots(),
        ),
        "gemini": lambda: collect_gemini(args.gemini_root, args.include_agents, args.gemini_history_mode),
    }
    results = [collectors[source]() for source in args.sources]
    report_data = (
        summarize_all_periods(results, target_date, target_tz, args.include_paths)
        if args.period == "all"
        else summarize(results, target_date, target_tz, args.period, args.include_paths)
    )
    rendered = (
        json.dumps(report_data, ensure_ascii=False, indent=2)
        if args.format == "json"
        else markdown_all_periods(report_data) if args.period == "all" else markdown_report(report_data)
    )
    if args.output:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(rendered + "\n", encoding="utf-8")
    else:
        try:
            print(rendered)
        except UnicodeEncodeError:
            sys.stdout.buffer.write((rendered + "\n").encode("utf-8"))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
