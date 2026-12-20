from __future__ import annotations

from collections import defaultdict
import json
from pathlib import Path

from categoriser.fingerprint import extract_fingerprint, is_message_sensitive_exception
from categoriser.models import CrashReport, Fingerprint, IngestSummary, IssueRecord
from categoriser.parser import parse_file

DEFAULT_STATE_PATH = Path(".categoriser_state.json")
MAX_VARIANTS_PER_ISSUE = 16
DEFAULT_JACCARD_THRESHOLD = 0.50
DEFAULT_CLASS_JACCARD_THRESHOLD = 0.60
MIN_SPECIFIC_MESSAGE_LEN = 16
CALLEE_OWNED_EXCEPTIONS = frozenset(
    {
        "java.util.ConcurrentModificationException",
        "java.lang.OutOfMemoryError",
        "android.database.sqlite.SQLiteDatabaseLockedException",
        "java.lang.StackOverflowError",
    }
)
GENERIC_MESSAGES = frozenset(
    {
        "null",
        "start failed.",
        "required value was null.",
        "index out of bounds",
        "parameter specified as non-null is null",
        "timeout",
    }
)


def _frame_class(frame: str) -> str:
    if "." not in frame:
        return frame
    return frame.rsplit(".", 1)[0]


def _jaccard(left: set[str], right: set[str]) -> float:
    if not left or not right:
        return 0.0
    union = len(left | right)
    if union == 0:
        return 0.0
    return len(left & right) / union


def _is_specific_message(message: str) -> bool:
    if len(message) < MIN_SPECIFIC_MESSAGE_LEN:
        return False
    lower = message.lower().strip()
    if lower in GENERIC_MESSAGES:
        return False
    return any(ch.isalpha() for ch in lower)


class IssueStore:
    def __init__(
        self,
        jaccard_threshold: float = DEFAULT_JACCARD_THRESHOLD,
        class_jaccard_threshold: float = DEFAULT_CLASS_JACCARD_THRESHOLD,
    ) -> None:
        self.jaccard_threshold = jaccard_threshold
        self.class_jaccard_threshold = class_jaccard_threshold
        self.current_week = 0
        self.next_issue_number = 1
        self.seen_report_ids: set[str] = set()
        self.issues: dict[str, IssueRecord] = {}
        self.history: list[dict[str, object]] = []
        self._exact_index: dict[str, str] = {}
        self._frame_index: dict[tuple[str, str], set[str]] = defaultdict(set)
        self._class_index: dict[tuple[str, str], set[str]] = defaultdict(set)
        self._msg_index: dict[tuple[str, str], set[str]] = defaultdict(set)
        self._null_index: dict[tuple[str, ...], set[str]] = defaultdict(set)

    def reset(self) -> None:
        self.current_week = 0
        self.next_issue_number = 1
        self.seen_report_ids.clear()
        self.issues.clear()
        self.history.clear()
        self._exact_index.clear()
        self._frame_index.clear()
        self._class_index.clear()
        self._msg_index.clear()
        self._null_index.clear()

    def _index_fingerprint(self, issue_id: str, fp: Fingerprint) -> None:
        self._exact_index[fp.digest] = issue_id
        for frame in fp.match_frames:
            self._frame_index[(fp.exception_class, frame)].add(issue_id)
            self._class_index[(fp.exception_class, _frame_class(frame))].add(issue_id)
        if fp.app_frames and _is_specific_message(fp.normalized_message):
            self._msg_index[(fp.exception_class, fp.normalized_message)].add(issue_id)
        if fp.is_null_semantics and len(fp.top_frames) >= 2 and fp.app_frames:
            self._null_index[fp.top_frames[:2]].add(issue_id)

    def _rebuild_indexes(self) -> None:
        self._exact_index.clear()
        self._frame_index.clear()
        self._class_index.clear()
        self._msg_index.clear()
        self._null_index.clear()
        for issue_id, issue in self.issues.items():
            for digest in issue.known_digests:
                self._exact_index[digest] = issue_id
            for exc_class in issue.known_exception_classes:
                for fs in issue.known_frame_sets:
                    for frame in fs:
                        self._frame_index[(exc_class, frame)].add(issue_id)
                        self._class_index[(exc_class, _frame_class(frame))].add(
                            issue_id
                        )
                for msg in issue.known_messages:
                    if _is_specific_message(msg):
                        self._msg_index[(exc_class, msg)].add(issue_id)
            if issue.has_null_semantics:
                for fs in issue.known_frame_sets:
                    if len(fs) >= 2:
                        self._null_index[fs[:2]].add(issue_id)

    def _messages_compatible(self, fp: Fingerprint, issue: IssueRecord) -> bool:
        if not fp.app_frames or is_message_sensitive_exception(fp.exception_class):
            return fp.normalized_message in issue.known_messages
        return True

    def _match_issue(self, fp: Fingerprint) -> str | None:
        exact = self._exact_index.get(fp.digest)
        if exact is not None:
            return exact

        if (
            fp.app_frames
            and fp.exception_class in CALLEE_OWNED_EXCEPTIONS
        ):
            owner_candidates = self._frame_index.get(
                (fp.exception_class, fp.app_frames[0]), set()
            )
            for issue_id in sorted(owner_candidates):
                candidate = self.issues[issue_id]
                if any(fs and fs[0] == fp.app_frames[0] for fs in candidate.known_frame_sets):
                    return issue_id

        if fp.is_null_semantics and len(fp.top_frames) >= 2 and fp.app_frames:
            null_candidates = self._null_index.get(fp.top_frames[:2])
            if null_candidates:
                for issue_id in sorted(null_candidates):
                    candidate = self.issues[issue_id]
                    if candidate.has_null_semantics:
                        return issue_id

        match_frames = fp.match_frames
        frame_set = set(match_frames)
        class_set = {_frame_class(f) for f in match_frames}

        candidate_ids: set[str] = set()
        for frame in match_frames:
            candidate_ids.update(
                self._frame_index.get((fp.exception_class, frame), set())
            )
            if fp.app_frames:
                candidate_ids.update(
                    self._class_index.get(
                        (fp.exception_class, _frame_class(frame)), set()
                    )
                )

        best_id: str | None = None
        best_score = 0.0
        for issue_id in sorted(candidate_ids):
            issue = self.issues[issue_id]
            if not self._messages_compatible(fp, issue):
                continue
            for existing_fs in issue.known_frame_sets:
                ex_set = set(existing_fs)
                method_jaccard = _jaccard(frame_set, ex_set)
                if method_jaccard >= self.jaccard_threshold and method_jaccard > best_score:
                    best_score = method_jaccard
                    best_id = issue_id
                    continue
                if fp.app_frames:
                    ex_classes = {_frame_class(f) for f in existing_fs}
                    cls_jaccard = _jaccard(class_set, ex_classes)
                    if (
                        len(frame_set & ex_set) >= 1
                        and cls_jaccard >= self.class_jaccard_threshold
                        and cls_jaccard * 0.9 > best_score
                    ):
                        best_score = cls_jaccard * 0.9
                        best_id = issue_id

        if best_id is not None:
            return best_id

        if fp.app_frames and _is_specific_message(fp.normalized_message):
            msg_candidates = self._msg_index.get(
                (fp.exception_class, fp.normalized_message), set()
            )
            for issue_id in sorted(msg_candidates):
                issue = self.issues[issue_id]
                same_top = any(
                    fs and fs[0] == fp.app_frames[0] for fs in issue.known_frame_sets
                )
                if same_top:
                    continue
                if not fp.package or fp.package in issue.known_packages:
                    return issue_id

        return None

    def _create_issue(self, report: CrashReport, fp: Fingerprint, week: int) -> IssueRecord:
        issue_id = f"ISS-{self.next_issue_number:04d}"
        self.next_issue_number += 1
        issue = IssueRecord(
            issue_id=issue_id,
            title=fp.title,
            primary_fingerprint=fp.digest,
            exception_class=fp.exception_class,
            normalized_message=fp.normalized_message,
            example_trace=report.stack_trace,
            first_seen=report.timestamp,
            last_seen=report.timestamp,
        )
        self.issues[issue_id] = issue
        self._attach_report(issue, report, fp, week)
        return issue

    def _attach_report(
        self,
        issue: IssueRecord,
        report: CrashReport,
        fp: Fingerprint,
        week: int,
    ) -> None:
        issue.total_reports += 1
        if report.crashed:
            issue.crash_reports += 1
        if report.timestamp < issue.first_seen:
            issue.first_seen = report.timestamp
        if report.timestamp > issue.last_seen:
            issue.last_seen = report.timestamp
        issue.releases.add(report.release)
        issue.seen_weeks.add(week)
        issue.week_reports[week] = issue.week_reports.get(week, 0) + 1
        if report.user_id is not None:
            issue.users.add(report.user_id)
            issue.week_users.setdefault(week, set()).add(report.user_id)

        issue.known_digests.add(fp.digest)
        issue.known_exception_classes.add(fp.exception_class)
        if fp.normalized_message and len(issue.known_messages) < MAX_VARIANTS_PER_ISSUE:
            issue.known_messages.add(fp.normalized_message)
        if fp.package:
            issue.known_packages.add(fp.package)
        if fp.is_null_semantics:
            issue.has_null_semantics = True
        match_frames = fp.match_frames
        if (
            match_frames
            and match_frames not in issue.known_frame_sets
            and len(issue.known_frame_sets) < MAX_VARIANTS_PER_ISSUE
        ):
            issue.known_frame_sets.append(match_frames)

        issue.reports.append(
            {
                "id": report.report_id,
                "time": report.timestamp,
                "release": report.release,
                "user": report.user_id,
                "device": report.device,
                "crashed": report.crashed,
                "week": week,
            }
        )
        self._index_fingerprint(issue.issue_id, fp)

    def ingest_reports(
        self,
        reports: list[CrashReport],
        invalid_count: int = 0,
        source: str = "<memory>",
    ) -> IngestSummary:
        self.current_week += 1
        week = self.current_week
        added_count = 0
        duplicate_count = 0
        new_issues = 0

        for report in reports:
            if report.report_id in self.seen_report_ids:
                duplicate_count += 1
                continue
            self.seen_report_ids.add(report.report_id)
            fp = extract_fingerprint(report.stack_trace)
            matched_id = self._match_issue(fp)
            if matched_id is None:
                self._create_issue(report, fp, week)
                new_issues += 1
            else:
                self._attach_report(self.issues[matched_id], report, fp, week)
            added_count += 1

        summary = IngestSummary(
            source=source,
            week=week,
            added_count=added_count,
            duplicate_count=duplicate_count,
            invalid_count=invalid_count,
            new_issues=new_issues,
            total_issues=len(self.issues),
        )
        self.history.append(
            {
                "source": source,
                "week": week,
                "added": added_count,
                "duplicates": duplicate_count,
                "invalid": invalid_count,
                "new_issues": new_issues,
                "total_issues": len(self.issues),
            }
        )
        return summary

    def ingest_file(self, path: Path) -> IngestSummary:
        parsed = parse_file(path)
        return self.ingest_reports(
            parsed.reports,
            invalid_count=parsed.invalid_count,
            source=path.name,
        )

    def save(self, path: Path = DEFAULT_STATE_PATH) -> None:
        payload = {
            "current_week": self.current_week,
            "next_issue_number": self.next_issue_number,
            "jaccard_threshold": self.jaccard_threshold,
            "class_jaccard_threshold": self.class_jaccard_threshold,
            "seen_report_ids": sorted(self.seen_report_ids),
            "history": self.history,
            "issues": {iid: issue.to_dict() for iid, issue in self.issues.items()},
        }
        temp_path = path.with_suffix(path.suffix + ".tmp")
        temp_path.write_text(json.dumps(payload), encoding="utf-8")
        temp_path.replace(path)

    @classmethod
    def load(
        cls,
        path: Path = DEFAULT_STATE_PATH,
        jaccard_threshold: float = DEFAULT_JACCARD_THRESHOLD,
        class_jaccard_threshold: float = DEFAULT_CLASS_JACCARD_THRESHOLD,
    ) -> IssueStore:
        store = cls(
            jaccard_threshold=jaccard_threshold,
            class_jaccard_threshold=class_jaccard_threshold,
        )
        if not path.exists():
            return store
        payload = json.loads(path.read_text(encoding="utf-8"))
        store.current_week = int(payload["current_week"])
        store.next_issue_number = int(payload["next_issue_number"])
        store.seen_report_ids = set(payload["seen_report_ids"])
        store.history = list(payload.get("history", []))
        store.issues = {
            iid: IssueRecord.from_dict(data) for iid, data in payload["issues"].items()
        }
        store._rebuild_indexes()
        return store
