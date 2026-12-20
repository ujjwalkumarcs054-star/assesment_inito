import unittest

from categoriser.fingerprint import extract_fingerprint, normalize_message


class FingerprintTests(unittest.TestCase):
    def test_line_numbers_do_not_change_digest(self) -> None:
        trace_a = (
            "java.lang.IllegalArgumentException: Cannot round NaN value.\n"
            "\tat com.acme.app.chart.MoodChart.draw(MoodChart.kt:102)\n"
            "\tat com.acme.app.chart.MoodChart.onDraw(MoodChart.kt:61)\n"
            "\tat android.view.View.draw(View.java:1200)\n"
        )
        trace_b = (
            "java.lang.IllegalArgumentException: Cannot round NaN value.\n"
            "\tat com.acme.app.chart.MoodChart.draw(MoodChart.kt:240)\n"
            "\tat com.acme.app.chart.MoodChart.onDraw(MoodChart.kt:88)\n"
            "\tat android.view.View.draw(View.java:1499)\n"
        )
        self.assertEqual(extract_fingerprint(trace_a).digest, extract_fingerprint(trace_b).digest)

    def test_unwraps_caused_by_and_walks_up_for_app_frames(self) -> None:
        trace = (
            "java.lang.RuntimeException: Sync failed\n"
            "\tat com.acme.app.sync.SyncWorker.doWork(SyncWorker.kt:44)\n"
            "\tat kotlinx.coroutines.DispatchedTask.run(DispatchedTask.kt:102)\n"
            "Caused by: java.net.SocketException: Socket closed\n"
            "\tat java.net.SocketInputStream.read(SocketInputStream.java:150)\n"
            "\t... 8 more\n"
        )
        fp = extract_fingerprint(trace)
        self.assertEqual(fp.exception_class, "java.net.SocketException")
        self.assertEqual(fp.app_frames, ("com.acme.app.sync.SyncWorker.doWork",))

    def test_message_normalization_preserves_http_status_and_strips_noise(self) -> None:
        msg_1 = "HTTP 500 for GET https://api.acme.app/v2/items?since=123&cursor=abc999"
        msg_2 = "HTTP 500 for GET https://api.acme.app/v2/items?since=999&cursor=def111"
        msg_3 = "HTTP 401 for GET https://api.acme.app/v2/me"
        self.assertEqual(normalize_message(msg_1), normalize_message(msg_2))
        self.assertNotEqual(normalize_message(msg_1), normalize_message(msg_3))

    def test_normalizes_uuid_datetime_date_and_hex(self) -> None:
        self.assertIn("<uuid>", normalize_message("Draft 6450130e-6411-d31a-ae13-feed23e31c9f committed"))
        self.assertIn("<datetime>", normalize_message("Text '2026-11-15T13:03:20' could not be parsed"))
        self.assertIn("<date>", normalize_message("Text '09/11/2023' could not be parsed"))
        self.assertIn("<hex>", normalize_message("Font resource ID #0x7f090012 missing"))

    def test_lambda_index_is_normalized(self) -> None:
        trace_1 = (
            "java.lang.IllegalStateException: Boom\n"
            "\tat com.acme.app.editor.ViewModel$onSave$1.invokeSuspend(ViewModel.kt:40)\n"
        )
        trace_2 = (
            "java.lang.IllegalStateException: Boom\n"
            "\tat com.acme.app.editor.ViewModel$onSave$2.invokeSuspend(ViewModel.kt:42)\n"
        )
        self.assertEqual(extract_fingerprint(trace_1).digest, extract_fingerprint(trace_2).digest)

    def test_framework_only_trace_uses_fallback_frames(self) -> None:
        trace = (
            "java.lang.IndexOutOfBoundsException: Invalid position 12\n"
            "\tat androidx.recyclerview.widget.RecyclerView.validate(RecyclerView.java:100)\n"
            "\tat android.view.View.layout(View.java:200)\n"
        )
        fp = extract_fingerprint(trace)
        self.assertEqual(fp.app_frames, ())
        self.assertEqual(
            fp.fallback_frames,
            (
                "androidx.recyclerview.widget.RecyclerView.validate",
                "android.view.View.layout",
            ),
        )


if __name__ == "__main__":
    unittest.main()
