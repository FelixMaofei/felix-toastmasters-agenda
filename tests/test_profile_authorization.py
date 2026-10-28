"""Exercise profile persistence using only synthetic data and temporary roots."""

from __future__ import annotations

import importlib.util
import json
import os
import tempfile
import unittest
from contextlib import ExitStack
from pathlib import Path
from unittest.mock import patch


SKILL_ROOT = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location(
    "agenda_profile_authorization_runner", SKILL_ROOT / "scripts" / "run_agenda.py"
)
assert SPEC is not None and SPEC.loader is not None
runner = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(runner)


class ProfileAuthorizationTests(unittest.TestCase):
    def setUp(self) -> None:
        temp = tempfile.TemporaryDirectory(prefix="agenda-profile-regression-")
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.local_root = self.root / "local-profiles"
        self.bundled_root = self.root / "bundled-profiles"
        contexts = ExitStack()
        self.addCleanup(contexts.close)
        contexts.enter_context(
            patch.dict(
                os.environ,
                {"TOASTMASTERS_AGENDA_PROFILE_ROOT": str(self.local_root)},
            )
        )
        contexts.enter_context(patch.object(runner, "BUNDLED_PROFILE_ROOT", self.bundled_root))
        self.builder = runner.load_agenda_builder()
        self.club_name = "Synthetic Consent Test Club"
        self.profile_path = self.builder.stored_club_profile_path(self.club_name)
        self.input_path = self.root / "meeting.json"
        self.data = {
            "club": {
                "name": self.club_name,
                "language": "en",
                "default_location": "Current default room",
                "club_intro": "Current reusable introduction",
            },
            "meeting": {
                "number": 1,
                "date": "2026-10-05",
                "start": "10:00",
                "end": "10:05",
                "location": "Current meeting room",
                "support_components": [],
            },
            "roles": [{"id": "rules_host", "person": "Synthetic Host"}],
            "agenda_overrides": [
                {"id": "rules", "minutes": 5},
                *[
                    {"id": item, "enabled": False}
                    for item in (
                        "president_opening",
                        "toastmaster_opening",
                        "guest_introduction",
                        "photo_break",
                        "sharing",
                        "awards",
                        "president_closing",
                    )
                ],
            ],
        }

    def write_profile(self, path: Path, introduction: str) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(
            json.dumps(
                {
                    "club": {
                        "name": self.club_name,
                        "language": "en",
                        "default_location": "Stored default room",
                        "club_intro": introduction,
                    }
                }
            ),
            encoding="utf-8",
        )

    def compute(self, *, update: bool = False):
        self.input_path.write_text(json.dumps(self.data), encoding="utf-8")
        code, payload, computed = runner.compute_facts(
            self.input_path,
            self.root / "output",
            club_profile=self.club_name,
            update_club_profile=update,
        )
        self.assertEqual(code, 0, payload)
        self.assertIsNotNone(computed)
        for key in ("computed_json", "markdown", "diagnostics", "manifest"):
            self.assertTrue(Path(payload["outputs"][key]).is_file(), key)
        self.assertEqual(computed["meeting"]["location"], "Current meeting room")
        return payload, computed

    def test_new_profile_is_not_created_without_authorization(self) -> None:
        payload, _ = self.compute()
        self.assertFalse(self.local_root.exists())
        self.assertEqual(payload["profile"]["status"], "not_used")
        self.assertNotIn("club_profile", payload["outputs"])

    def test_authorization_creates_a_new_profile(self) -> None:
        payload, _ = self.compute(update=True)
        saved = json.loads(self.profile_path.read_text(encoding="utf-8"))
        self.assertEqual(payload["profile"]["status"], "created")
        self.assertEqual(saved["club"]["club_intro"], "Current reusable introduction")
        self.assertNotIn("meeting", saved)

    def test_existing_profile_is_reused_without_writing(self) -> None:
        self.write_profile(self.profile_path, "Stored introduction")
        before = (self.profile_path.read_bytes(), self.profile_path.stat().st_mtime_ns)
        del self.data["club"]["language"]
        payload, computed = self.compute()
        self.assertEqual(payload["profile"]["status"], "reused")
        self.assertEqual(computed["club"]["language"], "en")
        self.assertEqual(computed["club"]["default_location"], "Current default room")
        self.assertEqual(
            (self.profile_path.read_bytes(), self.profile_path.stat().st_mtime_ns),
            before,
        )

    def test_authorization_updates_an_existing_profile(self) -> None:
        self.write_profile(self.profile_path, "Stored introduction")
        del self.data["club"]["language"]
        payload, _ = self.compute(update=True)
        saved = json.loads(self.profile_path.read_text(encoding="utf-8"))
        self.assertEqual(payload["profile"]["status"], "updated")
        self.assertEqual(saved["club"]["club_intro"], "Current reusable introduction")
        self.assertEqual(saved["club"]["language"], "en")
        self.assertNotIn("meeting", saved)

    def test_bundled_profile_is_reused_without_local_copy_or_write(self) -> None:
        bundled_path = self.builder.stored_club_profile_path(
            self.club_name, profile_root=self.bundled_root
        )
        self.write_profile(bundled_path, "Bundled introduction")
        before = (bundled_path.read_bytes(), bundled_path.stat().st_mtime_ns)
        del self.data["club"]["language"]
        payload, computed = self.compute()
        self.assertEqual(payload["profile"]["status"], "bundled")
        self.assertEqual(computed["club"]["language"], "en")
        self.assertEqual(computed["club"]["default_location"], "Current default room")
        self.assertEqual(payload["outputs"]["club_profile"], str(bundled_path))
        self.assertFalse(self.local_root.exists())
        self.assertEqual((bundled_path.read_bytes(), bundled_path.stat().st_mtime_ns), before)


if __name__ == "__main__":
    unittest.main()
