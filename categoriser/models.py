from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(frozen=True)
class CrashReport:
    report_id: str
    timestamp: str
    release: str
    user_id: str | None
    device: str
    crashed: bool
    stack_trace: str
    label: str | None = None


@dataclass(frozen=True)
class ParseResult:
    reports: list[CrashReport]
    invalid_count: int


@dataclass(frozen=True)
class Fingerprint:
    digest: str
    exception_class: str
    normalized_message: str
    raw_message: str
    app_frames: tuple[str, ...]
    fallback_frames: tuple[str, ...]
    top_frames: tuple[str, ...]
    package: str
    title: str
    is_null_semantics: bool

    @property
    def match_frames(self) -> tuple[str, ...]:
        return self.app_frames if self.app_frames else self.fallback_frames


@dataclass
class IssueRecord:
    issue_id: str
    title: str
    primary_fingerprint: str
    exception_class: str
    normalized_message: str
    example_trace: str
    first_seen: str
    last_seen: str
    total_reports: int = 0
    crash_reports: int = 0
    users: set[str] = field(default_factory=set)
    releases: set[str] = field(default_factory=set)
    seen_weeks: set[int] = field(default_factory=set)
    week_reports: dict[int, int] = field(default_factory=dict)
    week_users: dict[int, set[str]] = field(default_factory=dict)
    known_digests: set[str] = field(default_factory=set)
    known_frame_sets: list[tuple[str, ...]] = field(default_factory=list)
    known_exception_classes: set[str] = field(default_factory=set)
    known_messages: set[str] = field(default_factory=set)
    known_packages: set[str] = field(default_factory=set)
    has_null_semantics: bool = False
    reports: list[dict[str, object]] = field(default_factory=list)

    def to_dict(self) -> dict[str, object]:
        return {
            "issue_id": self.issue_id,
            "title": self.title,
            "primary_fingerprint": self.primary_fingerprint,
            "exception_class": self.exception_class,
            "normalized_message": self.normalized_message,
            "example_trace": self.example_trace,
            "first_seen": self.first_seen,
            "last_seen": self.last_seen,
            "total_reports": self.total_reports,
            "crash_reports": self.crash_reports,
            "users": sorted(self.users),
            "releases": sorted(self.releases),
            "seen_weeks": sorted(self.seen_weeks),
            "week_reports": {str(k): v for k, v in self.week_reports.items()},
            "week_users": {str(k): sorted(v) for k, v in self.week_users.items()},
            "known_digests": sorted(self.known_digests),
            "known_frame_sets": [list(fs) for fs in self.known_frame_sets],
            "known_exception_classes": sorted(self.known_exception_classes),
            "known_messages": sorted(self.known_messages),
            "known_packages": sorted(self.known_packages),
            "has_null_semantics": self.has_null_semantics,
            "reports": self.reports,
        }

    @classmethod
    def from_dict(cls, data: dict[str, object]) -> IssueRecord:
        return cls(
            issue_id=str(data["issue_id"]),
            title=str(data["title"]),
            primary_fingerprint=str(data["primary_fingerprint"]),
            exception_class=str(data["exception_class"]),
            normalized_message=str(data["normalized_message"]),
            example_trace=str(data["example_trace"]),
            first_seen=str(data["first_seen"]),
            last_seen=str(data["last_seen"]),
            total_reports=int(data["total_reports"]),
            crash_reports=int(data["crash_reports"]),
            users=set(data["users"]),
            releases=set(data["releases"]),
            seen_weeks={int(w) for w in data["seen_weeks"]},
            week_reports={int(k): int(v) for k, v in data["week_reports"].items()},
            week_users={int(k): set(v) for k, v in data["week_users"].items()},
            known_digests=set(data["known_digests"]),
            known_frame_sets=[tuple(fs) for fs in data["known_frame_sets"]],
            known_exception_classes=set(data["known_exception_classes"]),
            known_messages=set(data["known_messages"]),
            known_packages=set(data["known_packages"]),
            has_null_semantics=bool(data["has_null_semantics"]),
            reports=list(data["reports"]),
        )


@dataclass(frozen=True)
class IngestSummary:
    source: str
    week: int
    added_count: int
    duplicate_count: int
    invalid_count: int
    new_issues: int
    total_issues: int
