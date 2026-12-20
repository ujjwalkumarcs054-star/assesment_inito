from contextlib import redirect_stdout
import io
from pathlib import Path
import tempfile
import unittest

from categoriser.cli import main

WEEK_1 = """=== report r_1 ===
time: 2026-11-02T09:00:00Z
release: 1.0.0
user: u_1
device: Pixel 8 (Android 15)
crashed: yes

java.lang.NullPointerException: boom
\tat com.demo.app.Main.load(Main.kt:12)
\tat com.demo.app.Main.onCreate(Main.kt:5)
"""

WEEK_2 = """=== report r_1 ===
time: 2026-11-02T09:00:00Z
release: 1.0.0
user: u_1
device: Pixel 8 (Android 15)
crashed: yes

java.lang.NullPointerException: boom
\tat com.demo.app.Main.load(Main.kt:12)
\tat com.demo.app.Main.onCreate(Main.kt:5)

=== report r_2 ===
time: 2026-11-09T09:00:00Z
release: 1.1.0
user: u_2
device: Pixel 8 (Android 15)
crashed: yes

java.lang.NullPointerException: boom
\tat com.demo.app.Main.load(Main.kt:20)
\tat com.demo.app.Main.onCreate(Main.kt:8)
"""


class CliTests(unittest.TestCase):
    def test_ingest_show_list_reset_flow(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            state = root / "state.json"
            w1 = root / "w1.txt"
            w2 = root / "w2.txt"
            w1.write_text(WEEK_1, encoding="utf-8")
            w2.write_text(WEEK_2, encoding="utf-8")

            buf = io.StringIO()
            with redirect_stdout(buf):
                code = main(["--state", str(state), "ingest", str(w1)])
            self.assertEqual(code, 0)
            self.assertIn("Added: 1", buf.getvalue())
            self.assertIn("(new)", buf.getvalue())

            buf = io.StringIO()
            with redirect_stdout(buf):
                code = main(["--state", str(state), "ingest", str(w2)])
            self.assertEqual(code, 0)
            self.assertIn("Added: 1 | Duplicates: 1", buf.getvalue())
            self.assertIn("(ongoing)", buf.getvalue())

            buf = io.StringIO()
            with redirect_stdout(buf):
                code = main(["--state", str(state), "show", "ISS-0001"])
            self.assertEqual(code, 0)
            self.assertIn("r_1", buf.getvalue())
            self.assertIn("r_2", buf.getvalue())

            buf = io.StringIO()
            with redirect_stdout(buf):
                code = main(["--state", str(state), "reset"])
            self.assertEqual(code, 0)
            self.assertFalse(state.exists())


if __name__ == "__main__":
    unittest.main()
