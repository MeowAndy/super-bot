from __future__ import annotations

import importlib.util
import json
import tempfile
import unittest
from pathlib import Path

from superbot.control import lab_acceptance

WRAPPER_PATH = Path(__file__).resolve().parents[1] / "tools" / "lab_acceptance.py"
SPEC = importlib.util.spec_from_file_location("lab_acceptance_wrapper", WRAPPER_PATH)
assert SPEC is not None
lab_acceptance_wrapper = importlib.util.module_from_spec(SPEC)
assert SPEC.loader is not None
SPEC.loader.exec_module(lab_acceptance_wrapper)


class LabAcceptanceToolTests(unittest.TestCase):
    def test_lab_acceptance_runs_closed_loop_and_verifies_artifacts(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            output_dir = Path(tmp) / "lab"
            args = lab_acceptance.build_parser().parse_args(
                [
                    "--output-dir",
                    str(output_dir),
                    "--reset-output-dir",
                    "--api-token",
                    "api-secret",
                    "--onebot-token",
                    "ws-secret",
                    "--self-id",
                    "10000",
                    "--qq-group-id",
                    "30000",
                    "--qq-user-id",
                    "20000",
                    "--trigger-message",
                    "superbot #bnn kitten",
                ]
            )

            payload = lab_acceptance.run(args)

            self.assertTrue(payload["ok"], json.dumps(payload, ensure_ascii=False, indent=2))
            self.assertTrue(payload["lab_only"])
            self.assertFalse(payload["production_evidence"])
            self.assertTrue(payload["verify"]["ok"])
            artifacts = payload["artifacts"]
            for name in ("preflight", "smoke", "onebot_smoke", "external_evidence", "capture_summary", "verify"):
                self.assertTrue(Path(artifacts[name]).exists(), name)

            preflight = json.loads(Path(artifacts["preflight"]).read_text(encoding="utf-8"))
            self.assertTrue(preflight["lab_only"])
            self.assertTrue(preflight["ok"])
            self.assertTrue(any(item["capability_id"] == "yunzai.paint.image.draw" for item in _capabilities(output_dir)))

            capture_summary = json.loads(Path(artifacts["capture_summary"]).read_text(encoding="utf-8"))
            self.assertTrue(capture_summary["lab_only"])
            self.assertTrue(capture_summary["capture_ok"])
            self.assertEqual(capture_summary["capture_failures"], [])
            self.assertTrue(capture_summary["checks"]["new_dispatch_traces_present"])
            self.assertTrue(capture_summary["checks"]["new_send_trace_candidates_present"])
            self.assertTrue(capture_summary["checks"]["new_bridge_trace_command_rendered"])
            self.assertTrue(capture_summary["checks"]["new_delivery_trace_target_matches_trigger"])
            self.assertTrue(capture_summary["checks"]["new_expected_capability_trace_present"]["yunzai.paint.image.draw"])

            napcat_log = Path(artifacts["napcat_action_log"]).read_text(encoding="utf-8")
            self.assertIn('"action": "send_group_msg"', napcat_log)
            self.assertIn('"group_id": 30000', napcat_log)

    def test_repository_wrapper_exposes_packaged_main(self) -> None:
        self.assertIs(lab_acceptance_wrapper.main, lab_acceptance.main)


def _capabilities(output_dir: Path) -> list[dict[str, object]]:
    path = output_dir / "config" / "capabilities.json"
    payload = json.loads(path.read_text(encoding="utf-8"))
    self_or_items = payload if isinstance(payload, list) else []
    return [item for item in self_or_items if isinstance(item, dict)]


if __name__ == "__main__":
    unittest.main()
