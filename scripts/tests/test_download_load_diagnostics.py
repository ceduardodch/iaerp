"""El exportador conserva causas estáticas y descarta contenido privado del log."""

import importlib.util
import json
import unittest
from pathlib import Path

SPEC = importlib.util.spec_from_file_location(
    "diagnostics", Path(__file__).resolve().parents[1] / "download_load_diagnostics.py"
)
diagnostics = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(diagnostics)


class DownloadDiagnosticsTest(unittest.TestCase):
    def test_application_cause_uses_local_message_and_discards_untrusted_payload(self):
        secret = (
            "PRIVATE_CANARY_" + "8" * 49
        )  # pragma: allowlist secret -- canario sintético
        line = "2026-12-08T13:00:00.000Z " + json.dumps(
            {
                "level": "warning",
                "event": "tax.load.failed",
                "error_code": "INVALID_XML",
                "message": secret,
                "url": "https://secret.invalid/?token=" + secret,
                "xml": secret,
                "actor": secret,
                "correlation_id": secret,
                "error_id": "11111111-1111-4111-8111-111111111111",
            }
        )
        result = diagnostics.summarize(line)
        [record] = result["records"]
        self.assertEqual(record["error_code"], "INVALID_XML")
        self.assertEqual(
            record["message"], diagnostics.application_causes()["INVALID_XML"]
        )
        self.assertEqual(record["error_id"], "11111111-1111-4111-8111-111111111111")
        self.assertNotIn(secret, json.dumps(result))
        self.assertNotIn("secret.invalid", json.dumps(result))

    def test_celery_prefix_does_not_hide_application_cause(self):
        line = (
            "2026-12-08T13:00:00.000Z [2026-12-08 13:00:00: WARNING/ForkPoolWorker-1] "
            + json.dumps(
                {
                    "level": "warning",
                    "event": "tax.load.failed",
                    "error_code": "STORAGE_ERROR",
                    "message": "PRIVATE_SECRET",
                    "source": "XML_RECOVERY",
                    "stage": "storage",
                }
            )
        )
        [record] = diagnostics.summarize(line)["records"]
        self.assertEqual(record["error_code"], "STORAGE_ERROR")
        self.assertEqual(record["source"], "XML_RECOVERY")
        self.assertEqual(record["stage"], "storage")
        self.assertNotIn("PRIVATE_SECRET", json.dumps(record))

    def test_free_text_cannot_inject_exception_classes_or_frames(self):
        for structured in [True, False]:
            text = 'ConfidentialPayrollError https://x.invalid/PrivateTokenError File "/app/app/services/PrivateName.py", line 1, in PrivateFunction'
            payload = (
                json.dumps(
                    {"level": "error", "message": text, "error_type": "RuntimeError"}
                )
                if structured
                else text
            )
            result = diagnostics.summarize("2026-12-08T13:00:00.000Z " + payload)
            encoded = json.dumps(result)
            for private in [
                "ConfidentialPayroll",
                "PrivateToken",
                "PrivateName",
                "PrivateFunction",
            ]:
                self.assertNotIn(private, encoded)
            if structured:
                self.assertEqual(
                    result["records"][0]["error_classes"], ["RuntimeError"]
                )

    def test_foreign_error_code_is_not_exported(self):
        for code in [
            "SECRET_CODE",
            {"secret": "SECRET_CODE"},  # pragma: allowlist secret -- canario sintético
            ["SECRET_CODE"],
        ]:  # pragma: allowlist secret -- canario sintético
            result = diagnostics.summarize(
                "2026-12-08T13:00:00.000Z "
                + json.dumps(
                    {
                        "level": "error",
                        "error_code": code,
                    }
                )
            )
            self.assertNotIn("SECRET_CODE", json.dumps(result))

    def test_sri_session_failure_is_preserved(self):
        result = diagnostics.summarize(
            "2026-12-08T13:00:00.000Z "
            + json.dumps(
                {
                    "company": "btob",
                    "status": "ATTENTION",
                    "error": "STAGE_browser: SRI_SESSION_REQUIRED",
                }
            )
        )
        self.assertEqual(result["records"][0]["error_codes"], ["SRI_SESSION_REQUIRED"])

    def test_success_is_not_counted_as_error(self):
        result = diagnostics.summarize(
            "2026-12-08T13:00:00.000Z "
            + json.dumps(
                {
                    "status": "COMPLETED",
                    "errors": 0,
                    "error": None,
                }
            )
        )
        self.assertEqual(result["matched_error_lines"], 0)


if __name__ == "__main__":
    unittest.main()
