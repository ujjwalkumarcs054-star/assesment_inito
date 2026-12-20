from __future__ import annotations

import hashlib
import re

from categoriser.models import Fingerprint

LIBRARY_PREFIXES = (
    "java.",
    "javax.",
    "jdk.",
    "sun.",
    "com.sun.",
    "kotlin.",
    "kotlinx.",
    "android.",
    "androidx.",
    "com.android.",
    "dalvik.",
    "libcore.",
    "com.google.",
    "okhttp3.",
    "okio.",
    "retrofit2.",
    "com.squareup.",
    "org.json.",
    "org.apache.",
    "org.xml.",
    "org.w3c.",
    "io.reactivex.",
    "io.netty.",
    "io.ktor.",
    "org.slf4j.",
    "ch.qos.",
    "com.fasterxml.",
    "com.bumptech.",
    "com.facebook.",
    "org.jetbrains.",
    "coil.",
    "dagger.",
    "hilt.",
    "junit.",
    "org.junit.",
    "org.mockito.",
)

CAUSED_BY_RE = re.compile(r"(?m)^Caused by:\s*")
FRAME_RE = re.compile(r"^\s*at\s+([^\s(]+)\(")
EXC_CLASS_RE = re.compile(r"^([A-Za-z_$][A-Za-z0-9_.$]*)")
UUID_RE = re.compile(
    r"\b[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}\b"
)
ISO_DATETIME_RE = re.compile(
    r"\b\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d+)?(?:Z|[+-]\d{2}:\d{2})?\b"
)
DATE_SLASH_RE = re.compile(r"\b\d{1,4}/\d{1,2}/\d{1,4}\b")
URL_RE = re.compile(r"https?://[^\s?\"')]+(?:\?[^\s\"')]*)?")
HEX_PREFIX_RE = re.compile(r"\b0x[0-9a-fA-F]+\b")
ADDR_BRACE_RE = re.compile(r"\{[0-9a-fA-F]{6,}\b")
OBJ_HASH_RE = re.compile(r"@[0-9a-fA-F]{4,}\b")
PATH_RE = re.compile(r"(?:/[A-Za-z0-9._-]+){3,}")
QUOTED_DOUBLE_RE = re.compile(r'"[^"]*"')
HTTP_STATUS_RE = re.compile(r"\bHTTP\s+(\d{3})\b")
NUMBER_RE = re.compile(r"(?<![A-Za-z_])-?\d+(?:\.\d+)?(?![A-Za-z_])")
LONG_HEX_RE = re.compile(r"\b[0-9a-fA-F]{12,}\b")
LAMBDA_INDEX_RE = re.compile(r"\$(\d+)(?=[.$])")
SPACE_RE = re.compile(r"\s+")
MESSAGE_SENSITIVE_SUFFIXES = (
    "ApiException",
    "ParseException",
    "NumberFormatException",
    "JsonDataException",
)
NULL_MSG_MARKERS = (
    "required value was null",
    "parameter specified as non-null is null",
    "must not be null",
    "null object reference",
)


def is_library_frame(frame: str) -> bool:
    return frame.startswith(LIBRARY_PREFIXES)


def normalize_frame(frame: str) -> str:
    cleaned = frame.strip()
    cleaned = LAMBDA_INDEX_RE.sub("$<n>", cleaned)
    return cleaned


def _replace_url(match: re.Match[str]) -> str:
    url = match.group(0)
    base = url.split("?", 1)[0]
    scheme_end = base.find("://")
    if scheme_end == -1:
        return "<url>"
    rest = base[scheme_end + 3 :]
    slash = rest.find("/")
    if slash == -1:
        return "<url>"
    path = rest[slash:]
    path = UUID_RE.sub("<uuid>", path)
    path = NUMBER_RE.sub("<n>", path)
    return f"<url>{path}"


def normalize_message(message: str) -> str:
    text = message.strip()
    if not text:
        return ""
    text = text.splitlines()[0].strip()
    http_tokens: list[str] = []

    def _stash_http(match: re.Match[str]) -> str:
        idx = len(http_tokens)
        http_tokens.append(f"HTTP {match.group(1)}")
        return f"__HTTP_{idx}__"

    text = HTTP_STATUS_RE.sub(_stash_http, text)
    text = UUID_RE.sub("<uuid>", text)
    text = ISO_DATETIME_RE.sub("<datetime>", text)
    text = DATE_SLASH_RE.sub("<date>", text)
    text = URL_RE.sub(_replace_url, text)
    text = PATH_RE.sub("<path>", text)
    text = HEX_PREFIX_RE.sub("<hex>", text)
    text = ADDR_BRACE_RE.sub("{<hex>", text)
    text = OBJ_HASH_RE.sub("@<hex>", text)
    text = LONG_HEX_RE.sub("<hex>", text)
    text = QUOTED_DOUBLE_RE.sub('"<str>"', text)
    text = NUMBER_RE.sub("<n>", text)
    for idx, token in enumerate(http_tokens):
        text = text.replace(f"__HTTP_{idx}__", token)
    text = SPACE_RE.sub(" ", text).strip()
    if len(text) > 160:
        text = text[:160].rstrip()
    return text


def _dedupe_preserve_order(items: list[str]) -> list[str]:
    seen: set[str] = set()
    result: list[str] = []
    for item in items:
        if item not in seen:
            seen.add(item)
            result.append(item)
    return result


def _extract_package(frame: str) -> str:
    parts = frame.split(".")
    if len(parts) <= 2:
        return ""
    return ".".join(parts[:-2])


def _short_exception_name(exception_class: str) -> str:
    return exception_class.rsplit(".", 1)[-1].replace("$", ".")


def _short_frame_name(frame: str) -> str:
    parts = frame.split(".")
    if len(parts) >= 2:
        cls = parts[-2].split("$", 1)[0]
        method = parts[-1]
        return f"{cls}.{method}"
    return frame


def _is_null_semantics(exception_class: str, raw_message: str) -> bool:
    if exception_class in (
        "java.lang.NullPointerException",
        "kotlin.KotlinNullPointerException",
        "kotlin.UninitializedPropertyAccessException",
    ):
        return True
    lower = raw_message.lower()
    return any(marker in lower for marker in NULL_MSG_MARKERS)


def build_title(
    exception_class: str,
    normalized_message: str,
    match_frames: tuple[str, ...],
) -> str:
    short_exc = _short_exception_name(exception_class)
    if match_frames:
        loc = _short_frame_name(match_frames[0])
        if normalized_message and len(normalized_message) <= 64:
            return f"{short_exc} in {loc}: {normalized_message}"
        return f"{short_exc} in {loc}"
    if normalized_message and len(normalized_message) <= 64:
        return f"{short_exc}: {normalized_message}"
    return short_exc


def is_message_sensitive_exception(exception_class: str) -> bool:
    return exception_class.endswith(MESSAGE_SENSITIVE_SUFFIXES)


def extract_fingerprint(stack_trace: str) -> Fingerprint:
    sections = [s.strip() for s in CAUSED_BY_RE.split(stack_trace) if s.strip()]
    root_section = sections[-1] if sections else stack_trace.strip()
    root_lines = [line.strip() for line in root_section.splitlines() if line.strip()]
    header = root_lines[0] if root_lines else "UnknownException"

    exc_match = EXC_CLASS_RE.match(header)
    if exc_match:
        exception_class = exc_match.group(1)
        after = header[exc_match.end() :]
        raw_message = after[1:].strip() if after.startswith(":") else after.strip()
    else:
        exception_class = header.split(":", 1)[0].strip() or "UnknownException"
        raw_message = header.split(":", 1)[1].strip() if ":" in header else ""

    app_frames_raw: list[str] = []
    root_frames_raw: list[str] = []

    for sec_idx in range(len(sections) - 1, -1, -1):
        for line in sections[sec_idx].splitlines():
            frame_match = FRAME_RE.match(line)
            if not frame_match:
                continue
            raw_frame = frame_match.group(1)
            norm = normalize_frame(raw_frame)
            if sec_idx == len(sections) - 1:
                root_frames_raw.append(norm)
            if not is_library_frame(raw_frame):
                app_frames_raw.append(norm)

    app_frames = tuple(_dedupe_preserve_order(app_frames_raw)[:6])
    fallback_frames = tuple(_dedupe_preserve_order(root_frames_raw)[:6])
    match_frames = app_frames if app_frames else fallback_frames
    top_frames = match_frames[:3]
    normalized_message = normalize_message(raw_message)
    package = _extract_package(app_frames[0]) if app_frames else ""
    null_sem = _is_null_semantics(exception_class, raw_message)

    parts = [exception_class, "|".join(top_frames)]
    if (
        not app_frames
        or is_message_sensitive_exception(exception_class)
        or len(top_frames) == 1
    ):
        parts.append(normalized_message)
    key = "\n".join(parts)
    digest = hashlib.sha256(key.encode("utf-8")).hexdigest()[:16]
    title = build_title(exception_class, normalized_message, match_frames)

    return Fingerprint(
        digest=digest,
        exception_class=exception_class,
        normalized_message=normalized_message,
        raw_message=raw_message,
        app_frames=app_frames,
        fallback_frames=fallback_frames,
        top_frames=top_frames,
        package=package,
        title=title,
        is_null_semantics=null_sem,
    )
