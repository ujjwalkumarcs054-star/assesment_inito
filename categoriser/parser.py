from __future__ import annotations

from datetime import datetime
from pathlib import Path
import re

from categoriser.models import CrashReport, ParseResult

HEADER_MARKER_RE = re.compile(r"(?m)^=== report\b")
HEADER_RE = re.compile(r"^=== report (\S+) ===$")
FIELD_RE = re.compile(r"^([a-zA-Z_][a-zA-Z0-9_]*):[ \t]*(.*)$")
FRAME_LINE_RE = re.compile(r"(?m)^\s*at\s+\S+\(")
REQUIRED_FIELDS = ("time", "release", "device", "crashed")
BOOL_VALUES = {"yes": True, "no": False}


def parse_timestamp(value: str) -> str | None:
    text = value.strip()
    if not text:
        return None
    if "T" not in text and " " not in text:
        return None
    try:
        dt = datetime.fromisoformat(text)
    except ValueError:
        return None
    if dt.tzinfo is None:
        return None
    return text


def parse_block(block: str) -> CrashReport | None:
    lines = block.splitlines()
    if not lines:
        return None
    header_match = HEADER_RE.match(lines[0].strip())
    if not header_match:
        return None
    report_id = header_match.group(1)
    if not report_id:
        return None

    fields: dict[str, str] = {}
    idx = 1
    while idx < len(lines):
        raw_line = lines[idx]
        stripped = raw_line.strip()
        if not stripped:
            idx += 1
            break
        field_match = FIELD_RE.match(stripped)
        if not field_match:
            return None
        key = field_match.group(1).lower()
        value = field_match.group(2).strip()
        fields[key] = value
        idx += 1

    for req in REQUIRED_FIELDS:
        if not fields.get(req):
            return None

    timestamp = parse_timestamp(fields["time"])
    if timestamp is None:
        return None

    crashed_raw = fields["crashed"].lower()
    if crashed_raw not in BOOL_VALUES:
        return None

    stack_trace = "\n".join(lines[idx:]).strip()
    if not stack_trace or not FRAME_LINE_RE.search(stack_trace):
        return None

    user_raw = fields.get("user", "").strip()
    user_id = user_raw if user_raw else None
    label_raw = fields.get("issue_id", "").strip()
    label = label_raw if label_raw else None

    return CrashReport(
        report_id=report_id,
        timestamp=timestamp,
        release=fields["release"],
        user_id=user_id,
        device=fields["device"],
        crashed=BOOL_VALUES[crashed_raw],
        stack_trace=stack_trace,
        label=label,
    )


def parse_text(text: str) -> ParseResult:
    starts = [m.start() for m in HEADER_MARKER_RE.finditer(text)]
    if not starts:
        invalid = 1 if text.strip() else 0
        return ParseResult(reports=[], invalid_count=invalid)

    reports: list[CrashReport] = []
    invalid_count = 0

    for i, start in enumerate(starts):
        end = starts[i + 1] if i + 1 < len(starts) else len(text)
        block = text[start:end].strip()
        if not block:
            continue
        parsed = parse_block(block)
        if parsed is None:
            invalid_count += 1
        else:
            reports.append(parsed)

    return ParseResult(reports=reports, invalid_count=invalid_count)


def parse_file(path: Path) -> ParseResult:
    content = path.read_text(encoding="utf-8", errors="replace")
    return parse_text(content)
