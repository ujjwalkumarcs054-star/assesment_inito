from __future__ import annotations

from categoriser.models import IssueRecord

DECAY_FACTOR = 0.25
LATEST_USER_WEIGHT = 10.0
LATEST_REPORT_WEIGHT = 0.5
PAST_USER_WEIGHT = 1.0
MAX_CRASH_BOOST = 0.5


def compute_status(issue: IssueRecord, current_week: int) -> str:
    if current_week <= 0 or not issue.seen_weeks:
        return "quiet"
    in_current = current_week in issue.seen_weeks
    in_previous = (current_week - 1) in issue.seen_weeks
    in_earlier = any(week < current_week for week in issue.seen_weeks)

    if in_current and not in_earlier:
        return "new"
    if in_current and in_previous:
        return "ongoing"
    if in_current:
        return "back"
    return "quiet"


def compute_importance(issue: IssueRecord, current_week: int) -> float:
    if current_week <= 0 or issue.total_reports == 0:
        return 0.0
    latest_users = len(issue.week_users.get(current_week, set()))
    latest_reports = issue.week_reports.get(current_week, 0)
    crash_ratio = issue.crash_reports / issue.total_reports
    severity = 1.0 + MAX_CRASH_BOOST * crash_ratio

    live_score = (
        latest_users * LATEST_USER_WEIGHT + latest_reports * LATEST_REPORT_WEIGHT
    ) * severity

    past_score = 0.0
    for week, users in issue.week_users.items():
        if week < current_week:
            age = current_week - week
            past_score += len(users) * PAST_USER_WEIGHT * (DECAY_FACTOR**age)

    return round(live_score + past_score, 2)


def rank_issues(
    issues: list[IssueRecord],
    current_week: int,
) -> list[tuple[IssueRecord, str, float]]:
    scored: list[tuple[IssueRecord, str, float]] = []
    for issue in issues:
        status = compute_status(issue, current_week)
        score = compute_importance(issue, current_week)
        scored.append((issue, status, score))

    scored.sort(
        key=lambda item: (
            item[2],
            len(item[0].week_users.get(current_week, set())),
            item[0].week_reports.get(current_week, 0),
            len(item[0].users),
            item[0].total_reports,
            item[0].issue_id,
        ),
        reverse=True,
    )
    return scored
