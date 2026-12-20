import unittest

from categoriser.parser import parse_block, parse_text


VALID_REPORT = """=== report r_001 ===
time: 2026-11-02T09:23:00Z
release: 4.1.0
user: u_100
device: Pixel 8 (Android 15)
crashed: yes

java.lang.IllegalArgumentException: Cannot round NaN value.
\tat com.example.app.chart.MoodChart.draw(MoodChart.kt:102)
\tat android.view.View.draw(View.java:1200)
"""


class ParserTests(unittest.TestCase):
    def test_valid_report_parses(self) -> None:
        result = parse_text(VALID_REPORT)
        self.assertEqual(result.invalid_count, 0)
        self.assertEqual(len(result.reports), 1)
        report = result.reports[0]
        self.assertEqual(report.report_id, "r_001")
        self.assertEqual(report.user_id, "u_100")
        self.assertTrue(report.crashed)
        self.assertEqual(report.release, "4.1.0")

    def test_missing_user_is_allowed(self) -> None:
        text = VALID_REPORT.replace("user: u_100\n", "").replace("crashed: yes", "crashed: no")
        report = parse_block(text)
        self.assertIsNotNone(report)
        assert report is not None
        self.assertIsNone(report.user_id)
        self.assertFalse(report.crashed)

    def test_missing_required_fields_rejected(self) -> None:
        for field in ("time: 2026-11-02T09:23:00Z\n", "release: 4.1.0\n", "device: Pixel 8 (Android 15)\n", "crashed: yes\n"):
            self.assertIsNone(parse_block(VALID_REPORT.replace(field, "")))

    def test_invalid_headers_and_timestamps_rejected(self) -> None:
        bad_header = VALID_REPORT.replace("=== report r_001 ===", "=== report ===")
        empty_id = VALID_REPORT.replace("=== report r_001 ===", "=== report  ===")
        bad_date = VALID_REPORT.replace("2026-11-02T09:23:00Z", "2026-13-45T99:00:00Z")
        word_date = VALID_REPORT.replace("2026-11-02T09:23:00Z", "yesterday")
        naive_date = VALID_REPORT.replace("2026-11-02T09:23:00Z", "2026-11-02T09:23:00")
        bad_crashed = VALID_REPORT.replace("crashed: yes", "crashed: maybe")
        for sample in (bad_header, empty_id, bad_date, word_date, naive_date, bad_crashed):
            self.assertIsNone(parse_block(sample))

    def test_missing_stack_frames_rejected(self) -> None:
        no_trace = VALID_REPORT.split("\n\n", 1)[0] + "\n\n"
        html_body = VALID_REPORT.split("\n\n", 1)[0] + "\n\n<html>502 Bad Gateway</html>\n"
        self.assertIsNone(parse_block(no_trace))
        self.assertIsNone(parse_block(html_body))

    def test_mixed_valid_and_invalid_stream(self) -> None:
        stream = (
            VALID_REPORT
            + "\n=== report ===\ntime: bad\n\nno trace\n"
            + "\n"
            + VALID_REPORT.replace("r_001", "r_002")
        )
        result = parse_text(stream)
        self.assertEqual(len(result.reports), 2)
        self.assertEqual(result.invalid_count, 1)


if __name__ == "__main__":
    unittest.main()
