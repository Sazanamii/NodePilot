import tempfile
import unittest
from pathlib import Path

from nodepilot.runtime.config import TelemetrySettings
from nodepilot.runtime.telemetry import Event, SQLiteTelemetry


class TelemetryTests(unittest.TestCase):
    def test_privacy_and_expiry(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "stats.db"
            event = Event(
                task_id="secret",
                action_id="secret",
                tool="secret",
                elapsed_ms=1,
                state="success",
                input_chars=4,
                output_chars=3,
            )
            now = [1]
            for enabled in (False, True):
                db = SQLiteTelemetry(
                    path, TelemetrySettings(enabled=enabled, retention_days=1), clock=lambda: now[0]
                )
                db.record(event)
                self.assertEqual(path.exists(), enabled)
            db.record(event)
            row = db.summarize("secret")
            self.assertEqual(row["calls"], 1)
            self.assertIsNone(row["client_tokens"])
            self.assertNotIn(b"secret", path.read_bytes())
            self.assertFalse(db.feedback("missing", "secret", True))
            self.assertTrue(db.feedback("secret", "secret", True))
            self.assertEqual(db.summarize("secret")["accepted"], 1)
            self.assertEqual(db.summarize("secret")["feedback_count"], 1)
            now[0] += 86400
            self.assertEqual(db.summarize("secret")["calls"], 0)
            self.assertFalse(db.feedback("secret", "secret", True))
