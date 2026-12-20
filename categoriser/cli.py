from __future__ import annotations

import argparse
from collections import Counter
from pathlib import Path
import shlex
import sys

from categoriser.models import IngestSummary, IssueRecord
from categoriser.parser import parse_file
from categoriser.ranking import compute_importance, compute_status, rank_issues
from categoriser.store import DEFAULT_STATE_PATH, IssueStore


def evaluate_labelled(
    path: Path,
    jaccard_threshold: float = 0.50,
    class_jaccard_threshold: float = 0.60,
) -> dict[str, object]:
    parsed = parse_file(path)
    store = IssueStore(
        jaccard_threshold=jaccard_threshold,
        class_jaccard_threshold=class_jaccard_threshold,
    )
    store.ingest_reports(parsed.reports, invalid_count=parsed.invalid_count, source=path.name)

    report_to_label = {r.report_id: r.label for r in parsed.reports if r.label is not None}
    report_to_cluster: dict[str, str] = {}
    for issue_id, issue in store.issues.items():
        for rep in issue.reports:
            rid = str(rep["id"])
            if rid in report_to_label:
                report_to_cluster[rid] = issue_id

    ids = sorted(report_to_cluster)
    tp = fp = fn = 0
    for i in range(len(ids)):
        li = report_to_label[ids[i]]
        ci = report_to_cluster[ids[i]]
        for j in range(i + 1, len(ids)):
            same_label = li == report_to_label[ids[j]]
            same_cluster = ci == report_to_cluster[ids[j]]
            if same_label and same_cluster:
                tp += 1
            elif same_cluster:
                fp += 1
            elif same_label:
                fn += 1

    precision = tp / (tp + fp) if (tp + fp) else 1.0
    recall = tp / (tp + fn) if (tp + fn) else 1.0
    f1 = 2 * precision * recall / (precision + recall) if (precision + recall) else 0.0

    label_counts = Counter(report_to_label.values())
    cluster_counts = Counter(report_to_cluster.values())
    return {
        "reports": len(ids),
        "invalid": parsed.invalid_count,
        "true_issues": len(label_counts),
        "predicted_issues": len(cluster_counts),
        "tp": tp,
        "fp": fp,
        "fn": fn,
        "precision": round(precision, 4),
        "recall": round(recall, 4),
        "f1": round(f1, 4),
    }


def format_summary(summary: IngestSummary) -> str:
    return "\n".join(
        [
            f"Processed: {summary.source} (week {summary.week})",
            f"  Added: {summary.added_count} | Duplicates: {summary.duplicate_count} | Invalid: {summary.invalid_count}",
            f"  New issues: {summary.new_issues} | Total issues: {summary.total_issues}",
        ]
    )


def format_issue_list(
    store: IssueStore,
    status_filter: str | None = None,
    limit: int | None = None,
    show_traces: bool = False,
) -> str:
    ranked = rank_issues(list(store.issues.values()), store.current_week)
    if status_filter:
        ranked = [item for item in ranked if item[1] == status_filter]
    if limit is not None:
        ranked = ranked[:limit]
    if not ranked:
        return "No issues found."

    counts = Counter(compute_status(i, store.current_week) for i in store.issues.values())
    lines = [
        f"Week {store.current_week} | Issues: {len(store.issues)} "
        f"(new={counts['new']}, ongoing={counts['ongoing']}, back={counts['back']}, quiet={counts['quiet']})",
        "",
    ]
    for rank, (issue, status, score) in enumerate(ranked, start=1):
        latest_u = len(issue.week_users.get(store.current_week, set()))
        latest_r = issue.week_reports.get(store.current_week, 0)
        releases = ", ".join(sorted(issue.releases))
        lines.append(
            f"{rank:>2}. [{issue.issue_id}] ({status}) score={score:.1f}  {issue.title}"
        )
        lines.append(
            f"    latest: {latest_u} users / {latest_r} reports | "
            f"total: {len(issue.users)} users / {issue.total_reports} reports | "
            f"releases: {releases}"
        )
        lines.append(f"    seen: {issue.first_seen} -> {issue.last_seen}")
        if show_traces:
            trace_lines = issue.example_trace.splitlines()[:4]
            for tline in trace_lines:
                lines.append(f"      {tline}")
    return "\n".join(lines)


def format_issue_detail(
    issue: IssueRecord,
    current_week: int,
    report_limit: int | None = 50,
) -> str:
    status = compute_status(issue, current_week)
    score = compute_importance(issue, current_week)
    releases = ", ".join(sorted(issue.releases))
    crash_pct = (issue.crash_reports / issue.total_reports * 100.0) if issue.total_reports else 0.0
    weekly = ", ".join(
        f"w{w}: {issue.week_reports.get(w, 0)}r/{len(issue.week_users.get(w, set()))}u"
        for w in sorted(issue.seen_weeks)
    )
    lines = [
        f"Issue: {issue.issue_id}",
        f"Title: {issue.title}",
        f"Status: {status} | Importance: {score:.1f}",
        f"Fingerprint: {issue.primary_fingerprint}",
        f"Reports: {issue.total_reports} ({crash_pct:.1f}% crashed) | Users: {len(issue.users)}",
        f"First seen: {issue.first_seen}",
        f"Last seen: {issue.last_seen}",
        f"Releases: {releases}",
        f"Weekly: {weekly}",
        "",
        "Example stack trace:",
        issue.example_trace,
        "",
    ]

    reports = issue.reports
    shown = reports if report_limit is None else reports[:report_limit]
    lines.append(f"Associated reports ({len(shown)} of {len(reports)}):")
    for rep in shown:
        user_text = str(rep["user"]) if rep["user"] is not None else "<anonymous>"
        crashed_text = "yes" if rep["crashed"] else "no"
        lines.append(
            f"  {rep['id']} | w{rep['week']} | {rep['time']} | {rep['release']} | "
            f"{user_text} | {rep['device']} | crashed={crashed_text}"
        )
    if report_limit is not None and len(reports) > report_limit:
        lines.append(f"  ... {len(reports) - report_limit} more (use --all to view all)")
    return "\n".join(lines)


def _run_session(state_path: Path) -> int:
    store = IssueStore.load(state_path)
    print("Crash Report Categoriser session. Commands: ingest <file>, list, show <id>, reset, quit")
    while True:
        try:
            raw = input("categoriser> ").strip()
        except EOFError:
            break
        if not raw:
            continue
        tokens = shlex.split(raw)
        cmd = tokens[0].lower()
        if cmd in ("quit", "exit"):
            break
        if cmd == "ingest" and len(tokens) == 2:
            path = Path(tokens[1])
            if not path.exists():
                print(f"File not found: {path}")
                continue
            summary = store.ingest_file(path)
            store.save(state_path)
            print(format_summary(summary))
            print()
            print(format_issue_list(store))
        elif cmd == "list":
            print(format_issue_list(store))
        elif cmd == "show" and len(tokens) == 2:
            issue = store.issues.get(tokens[1].upper())
            if issue is None:
                print(f"Unknown issue: {tokens[1]}")
            else:
                print(format_issue_detail(issue, store.current_week))
        elif cmd == "reset":
            store.reset()
            if state_path.exists():
                state_path.unlink()
            print("State cleared.")
        else:
            print("Invalid command. Use: ingest <file>, list, show <id>, reset, quit")
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="categoriser")
    parser.add_argument("--state", type=Path, default=DEFAULT_STATE_PATH)
    sub = parser.add_subparsers(dest="command", required=True)

    ingest_cmd = sub.add_parser("ingest")
    ingest_cmd.add_argument("file", type=Path)
    ingest_cmd.add_argument("--limit", type=int, default=None)
    ingest_cmd.add_argument("--traces", action="store_true")

    list_cmd = sub.add_parser("list")
    list_cmd.add_argument("--status", choices=("new", "ongoing", "back", "quiet"), default=None)
    list_cmd.add_argument("--limit", type=int, default=None)
    list_cmd.add_argument("--traces", action="store_true")

    show_cmd = sub.add_parser("show")
    show_cmd.add_argument("issue_id", type=str)
    show_cmd.add_argument("--limit", type=int, default=50)
    show_cmd.add_argument("--all", action="store_true")

    sub.add_parser("reset")

    eval_cmd = sub.add_parser("evaluate")
    eval_cmd.add_argument("file", type=Path)
    eval_cmd.add_argument("--jaccard", type=float, default=0.50)
    eval_cmd.add_argument("--class-jaccard", type=float, default=0.60)

    sub.add_parser("session")
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    state_path: Path = args.state

    if args.command == "reset":
        if state_path.exists():
            state_path.unlink()
        print("State cleared.")
        return 0

    if args.command == "evaluate":
        if not args.file.exists():
            print(f"File not found: {args.file}", file=sys.stderr)
            return 1
        metrics = evaluate_labelled(
            args.file,
            jaccard_threshold=args.jaccard,
            class_jaccard_threshold=args.class_jaccard,
        )
        for key, value in metrics.items():
            print(f"{key}: {value}")
        return 0

    if args.command == "session":
        return _run_session(state_path)

    store = IssueStore.load(state_path)

    if args.command == "ingest":
        if not args.file.exists():
            print(f"File not found: {args.file}", file=sys.stderr)
            return 1
        summary = store.ingest_file(args.file)
        store.save(state_path)
        print(format_summary(summary))
        print()
        print(format_issue_list(store, limit=args.limit, show_traces=args.traces))
        return 0

    if args.command == "list":
        print(
            format_issue_list(
                store,
                status_filter=args.status,
                limit=args.limit,
                show_traces=args.traces,
            )
        )
        return 0

    if args.command == "show":
        issue = store.issues.get(args.issue_id.upper())
        if issue is None:
            print(f"Unknown issue: {args.issue_id}", file=sys.stderr)
            return 1
        limit = None if args.all else args.limit
        print(format_issue_detail(issue, store.current_week, report_limit=limit))
        return 0

    return 1
