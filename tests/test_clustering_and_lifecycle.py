from pathlib import Path
import tempfile
import unittest

from categoriser.models import CrashReport
from categoriser.ranking import compute_status, rank_issues
from categoriser.store import IssueStore


def make_report(
    report_id: str,
    timestamp: str,
    release: str,
    user_id: str | None,
    stack_trace: str,
    crashed: bool = True,
) -> CrashReport:
    return CrashReport(
        report_id=report_id,
        timestamp=timestamp,
        release=release,
        user_id=user_id,
        device="Pixel 8 (Android 15)",
        crashed=crashed,
        stack_trace=stack_trace,
    )


TRACE_MOOD = (
    "java.lang.IllegalArgumentException: Cannot round NaN value.\n"
    "\tat com.acme.app.insights.MoodChart.drawAverage(MoodChart.kt:102)\n"
    "\tat com.acme.app.insights.MoodChart.onDraw(MoodChart.kt:61)\n"
)

TRACE_SYNC = (
    "java.net.SocketTimeoutException: timeout\n"
    "\tat com.acme.app.sync.SyncClient.push(SyncClient.kt:88)\n"
    "\tat com.acme.app.sync.SyncWorker.doWork(SyncWorker.kt:40)\n"
)


class ClusteringAndLifecycleTests(unittest.TestCase):
    def test_status_lifecycle_matches_readme_example(self) -> None:
        store = IssueStore()
        store.ingest_reports([make_report("r_01", "2026-11-01T10:00:00Z", "1.0", "u1", TRACE_MOOD)])
        issue_a = next(iter(store.issues.values())).issue_id
        self.assertEqual(compute_status(store.issues[issue_a], 1), "new")

        store.ingest_reports(
            [
                make_report("r_02", "2026-11-08T10:00:00Z", "1.0", "u2", TRACE_MOOD),
                make_report("r_03", "2026-11-08T11:00:00Z", "1.0", "u3", TRACE_SYNC),
            ]
        )
        issue_b = next(iid for iid in store.issues if iid != issue_a)
        self.assertEqual(compute_status(store.issues[issue_a], 2), "ongoing")
        self.assertEqual(compute_status(store.issues[issue_b], 2), "new")

        store.ingest_reports([make_report("r_04", "2026-11-15T10:00:00Z", "1.0", "u4", TRACE_SYNC)])
        self.assertEqual(compute_status(store.issues[issue_a], 3), "quiet")
        self.assertEqual(compute_status(store.issues[issue_b], 3), "ongoing")

        store.ingest_reports([make_report("r_05", "2026-11-22T10:00:00Z", "1.0", "u5", TRACE_MOOD)])
        self.assertEqual(compute_status(store.issues[issue_a], 4), "back")
        self.assertEqual(compute_status(store.issues[issue_b], 4), "quiet")
        self.assertEqual(store.issues[issue_a].total_reports, 3)
        self.assertEqual(len(store.issues[issue_a].users), 3)

    def test_duplicates_skipped_across_weeks_and_missing_user_not_counted(self) -> None:
        store = IssueStore()
        s1 = store.ingest_reports(
            [
                make_report("r_dup", "2026-11-01T10:00:00Z", "1.0", "u1", TRACE_MOOD),
                make_report("r_dup", "2026-11-01T10:05:00Z", "1.0", "u2", TRACE_MOOD),
                make_report("r_anon", "2026-11-01T10:10:00Z", "1.0", None, TRACE_MOOD),
            ]
        )
        self.assertEqual(s1.added_count, 2)
        self.assertEqual(s1.duplicate_count, 1)
        s2 = store.ingest_reports(
            [make_report("r_dup", "2026-11-08T10:00:00Z", "1.0", "u1", TRACE_MOOD)]
        )
        self.assertEqual(s2.added_count, 0)
        self.assertEqual(s2.duplicate_count, 1)
        issue = next(iter(store.issues.values()))
        self.assertEqual(issue.total_reports, 2)
        self.assertEqual(len(issue.users), 1)

    def test_helper_frame_insertion_keeps_same_issue_id(self) -> None:
        old_trace = (
            "java.lang.NullPointerException: Attempt to invoke virtual method 'String Author.getName()' on null\n"
            "\tat com.acme.app.feed.FeedAdapter.bindEntry(FeedAdapter.kt:88)\n"
            "\tat com.acme.app.feed.FeedAdapter.onBindViewHolder(FeedAdapter.kt:61)\n"
            "\tat com.acme.app.feed.FeedAdapter.onBindViewHolder(FeedAdapter.kt:34)\n"
        )
        new_trace = (
            "java.lang.NullPointerException: Attempt to invoke virtual method 'String Author.getName()' on null\n"
            "\tat com.acme.app.feed.FeedAdapter.bindAuthor(FeedAdapter.kt:109)\n"
            "\tat com.acme.app.feed.FeedAdapter.bindEntry(FeedAdapter.kt:93)\n"
            "\tat com.acme.app.feed.FeedAdapter.onBindViewHolder(FeedAdapter.kt:66)\n"
        )
        store = IssueStore()
        store.ingest_reports([make_report("r1", "2026-11-01T10:00:00Z", "4.2.0", "u1", old_trace)])
        first_id = next(iter(store.issues))
        store.ingest_reports([make_report("r2", "2026-11-08T10:00:00Z", "4.3.0", "u2", new_trace)])
        self.assertEqual(len(store.issues), 1)
        self.assertIn(first_id, store.issues)
        self.assertEqual(store.issues[first_id].releases, {"4.2.0", "4.3.0"})

    def test_renamed_class_and_method_keeps_same_issue_id(self) -> None:
        old_trace = (
            "java.lang.IllegalStateException: Draft 11111111-2222-3333-4444-555555555555 already committed\n"
            "\tat com.acme.app.editor.DraftStore.autosave(DraftStore.kt:73)\n"
            "\tat com.acme.app.editor.EditorViewModel$onTextChanged$1.invokeSuspend(EditorViewModel.kt:96)\n"
        )
        new_trace = (
            "java.lang.IllegalStateException: Draft aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee already committed\n"
            "\tat com.acme.app.editor.DraftRepository.persistDraft(DraftRepository.kt:78)\n"
            "\tat com.acme.app.editor.EditorViewModel$onTextChanged$2.invokeSuspend(EditorViewModel.kt:96)\n"
        )
        store = IssueStore()
        store.ingest_reports([make_report("r1", "2026-11-01T10:00:00Z", "4.2.0", "u1", old_trace)])
        store.ingest_reports([make_report("r2", "2026-11-08T10:00:00Z", "4.3.0", "u2", new_trace)])
        self.assertEqual(len(store.issues), 1)

    def test_null_semantics_change_keeps_same_issue_id(self) -> None:
        old_trace = (
            "java.lang.NullPointerException\n"
            "\tat com.acme.app.sync.SyncWorker.mergeRemote(SyncWorker.kt:150)\n"
            "\tat com.acme.app.sync.SyncWorker.doWork(SyncWorker.kt:64)\n"
        )
        new_trace = (
            "java.lang.IllegalArgumentException: Required value was null.\n"
            "\tat com.acme.app.sync.SyncWorker.mergeRemote(SyncWorker.kt:155)\n"
            "\tat com.acme.app.sync.SyncWorker.doWork(SyncWorker.kt:67)\n"
        )
        store = IssueStore()
        store.ingest_reports([make_report("r1", "2026-11-01T10:00:00Z", "4.2.0", "u1", old_trace)])
        store.ingest_reports([make_report("r2", "2026-11-08T10:00:00Z", "4.3.0", "u2", new_trace)])
        self.assertEqual(len(store.issues), 1)

    def test_distinct_callers_of_shared_getter_stay_separate(self) -> None:
        trace_a = (
            "kotlin.UninitializedPropertyAccessException: lateinit property binding has not been initialized\n"
            "\tat com.acme.app.ui.BaseFragment.getBinding(BaseFragment.kt:22)\n"
            "\tat com.acme.app.profile.ProfileFragment.onDestroyView(ProfileFragment.kt:140)\n"
        )
        trace_b = (
            "kotlin.UninitializedPropertyAccessException: lateinit property binding has not been initialized\n"
            "\tat com.acme.app.ui.BaseFragment.getBinding(BaseFragment.kt:22)\n"
            "\tat com.acme.app.search.SearchFragment.onResume(SearchFragment.kt:77)\n"
        )
        store = IssueStore()
        store.ingest_reports(
            [
                make_report("r1", "2026-11-01T10:00:00Z", "4.2.0", "u1", trace_a),
                make_report("r2", "2026-11-01T10:05:00Z", "4.2.0", "u2", trace_b),
            ]
        )
        self.assertEqual(len(store.issues), 2)

    def test_api_exception_status_codes_stay_separate(self) -> None:
        trace_401 = (
            "com.acme.app.net.ApiException: HTTP 401 for GET https://api.acme.app/v2/me\n"
            "\tat com.acme.app.net.ApiException$Companion.from(ApiException.kt:19)\n"
            "\tat com.acme.app.net.ApiClient.check(ApiClient.kt:71)\n"
        )
        trace_500 = (
            "com.acme.app.net.ApiException: HTTP 500 for GET https://api.acme.app/v2/entries?since=123\n"
            "\tat com.acme.app.net.ApiException$Companion.from(ApiException.kt:19)\n"
            "\tat com.acme.app.net.ApiClient.check(ApiClient.kt:71)\n"
        )
        store = IssueStore()
        store.ingest_reports(
            [
                make_report("r1", "2026-11-01T10:00:00Z", "4.2.0", "u1", trace_401),
                make_report("r2", "2026-11-01T10:05:00Z", "4.2.0", "u2", trace_500),
            ]
        )
        self.assertEqual(len(store.issues), 2)

    def test_concurrent_modification_same_top_frame_groups(self) -> None:
        trace_a = (
            "java.util.ConcurrentModificationException\n"
            "\tat com.acme.app.data.EntryCache.prune(EntryCache.kt:58)\n"
            "\tat com.acme.app.feed.FeedViewModel$refresh$1.invokeSuspend(FeedViewModel.kt:77)\n"
        )
        trace_b = (
            "java.util.ConcurrentModificationException\n"
            "\tat com.acme.app.data.EntryCache.prune(EntryCache.kt:81)\n"
            "\tat com.acme.app.data.EntryCache.put(EntryCache.kt:54)\n"
            "\tat com.acme.app.sync.SyncWorker.applyRemote(SyncWorker.kt:118)\n"
        )
        store = IssueStore()
        store.ingest_reports(
            [
                make_report("r1", "2026-11-01T10:00:00Z", "4.2.0", "u1", trace_a),
                make_report("r2", "2026-11-01T10:05:00Z", "4.2.0", "u2", trace_b),
            ]
        )
        self.assertEqual(len(store.issues), 1)

    def test_ranking_prefers_live_users_over_old_quiet_issue(self) -> None:
        store = IssueStore()
        old_reports = [
            make_report(f"old_{i}", "2026-11-01T10:00:00Z", "1.0", f"old_u{i}", TRACE_SYNC)
            for i in range(400)
        ]
        store.ingest_reports(old_reports)
        for wk in range(2, 5):
            store.ingest_reports(
                [
                    make_report(
                        f"live_{wk}_{i}",
                        f"2026-11-{wk * 7:02d}T10:00:00Z",
                        "2.0",
                        f"live_u{wk}_{i}",
                        TRACE_MOOD,
                    )
                    for i in range(10)
                ]
            )
        ranked = rank_issues(list(store.issues.values()), store.current_week)
        self.assertEqual(ranked[0][1], "ongoing")
        self.assertEqual(ranked[1][1], "quiet")

    def test_save_and_load_round_trip(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            state_path = Path(tmp) / "state.json"
            store = IssueStore()
            store.ingest_reports([make_report("r1", "2026-11-01T10:00:00Z", "1.0", "u1", TRACE_MOOD)])
            store.save(state_path)
            loaded = IssueStore.load(state_path)
            self.assertEqual(loaded.current_week, 1)
            self.assertEqual(len(loaded.issues), 1)
            self.assertIn("r1", loaded.seen_report_ids)
            dup = loaded.ingest_reports([make_report("r1", "2026-11-08T10:00:00Z", "1.0", "u1", TRACE_MOOD)])
            self.assertEqual(dup.duplicate_count, 1)


if __name__ == "__main__":
    unittest.main()
