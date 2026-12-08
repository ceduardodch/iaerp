"""El exportador conserva causas estáticas y descarta contenido privado del log."""

import importlib.util
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

SPEC = importlib.util.spec_from_file_location(
    "diagnostics", Path(__file__).resolve().parents[1] / "download_load_diagnostics.py"
)
diagnostics = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(diagnostics)


class DownloadDiagnosticsTest(unittest.TestCase):
    def test_catalog_is_read_as_data_without_executing_its_module(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            catalog = root / "backend/app/services/application_errors.py"
            catalog.parent.mkdir(parents=True)
            catalog.write_text(
                'raise RuntimeError("MODULE_MUST_NOT_EXECUTE")\n'
                'MESSAGES = {"HTTP_SERVER_ERROR": "Mensaje fijo y seguro."}\n',
                encoding="utf-8",
            )
            with patch.object(diagnostics, "__file__", str(root / "scripts/export.py")):
                self.assertEqual(
                    diagnostics.general_application_causes(),
                    {"HTTP_SERVER_ERROR": "Mensaje fijo y seguro."},
                )

    def test_general_application_error_uses_catalog_without_copying_message_or_route(
        self,
    ):
        private = "ConfidentialAccountError_" + "9" * 49
        line = "2026-12-08T13:00:00.000Z [WARNING/ForkPoolWorker-1] " + json.dumps(
            {
                "event": "app.error",
                "error_code": "HTTP_SERVER_ERROR",
                "level": "ERROR",
                "source": "API",
                "error_type": "HTTPException",
                "status_code": 503,
                "message": private,
                "route": "/api/v1/invoices/" + private,
                "tenant_id": private,
                "actor": private,
                "correlation_id": "11111111-1111-4111-8111-111111111111",
            }
        )
        catalog = {"HTTP_SERVER_ERROR": "El servidor no pudo completar la solicitud."}
        with patch.object(
            diagnostics, "general_application_causes", return_value=catalog
        ):
            [record] = diagnostics.summarize(line)["records"]
        self.assertEqual(record["event"], "app.error")
        self.assertEqual(record["source"], "API")
        self.assertEqual(record["level"], "error")
        self.assertEqual(record["status_code"], 503)
        self.assertEqual(record["message"], catalog["HTTP_SERVER_ERROR"])
        self.assertEqual(record["error_classes"], ["HTTPException"])
        self.assertNotIn("route", record)
        self.assertNotIn(private, json.dumps(record))

    def test_general_catalog_does_not_accept_a_tax_code_or_external_code(self):
        with patch.object(
            diagnostics,
            "general_application_causes",
            return_value={"HTTP_SERVER_ERROR": "Fallo de la solicitud."},
        ):
            for code in ["INVALID_XML", "PrivateTokenError", ["PrivateTokenError"]]:
                [record] = diagnostics.summarize(
                    "2026-12-08T13:00:00.000Z "
                    + json.dumps(
                        {"event": "app.error", "level": "ERROR", "error_code": code}
                    )
                )["records"]
                self.assertNotIn("error_code", record)
                self.assertNotIn("message", record)
                self.assertNotIn("PrivateTokenError", json.dumps(record))

    def test_general_error_preserves_only_bounded_http_status_and_known_source(self):
        for source in (
            "WORKER",
            "FRONTEND",
            "PrivateTokenError",
            {"secret": "private"},  # pragma: allowlist secret -- synthetic malformed metadata
        ):
            for status in (400, 599, 0, 600, True, "503", {"private": "secret"}):
                with patch.object(
                    diagnostics, "general_application_causes", return_value={}
                ):
                    [record] = diagnostics.summarize(
                        "2026-12-08T13:00:00.000Z "
                        + json.dumps(
                            {
                                "event": "app.error",
                                "level": "WARNING",
                                "source": source,
                                "status_code": status,
                            }
                        )
                    )["records"]
                if isinstance(source, str) and source in ("WORKER", "FRONTEND"):
                    self.assertEqual(record["source"], source)
                else:
                    self.assertNotIn("source", record)
                if type(status) is int and 100 <= status <= 599:
                    self.assertEqual(record["status_code"], status)
                else:
                    self.assertNotIn("status_code", record)

    def test_real_general_catalog_and_http_status_alias_are_supported(self):
        catalog = diagnostics.general_application_causes()
        self.assertIn("FRONTEND_ERROR", catalog)
        for kind in (
            "Error",
            "TypeError",
            "RangeError",
            "ReferenceError",
            "SyntaxError",
            "UnknownError",
        ):
            [record] = diagnostics.summarize(
                "2026-12-08T13:00:00.000Z "
                + json.dumps(
                    {
                        "event": "app.error",
                        "level": "ERROR",
                        "source": "FRONTEND",
                        "error_code": "FRONTEND_ERROR",
                        "error_type": kind,
                        "http_status": 503,
                        "message": "PrivateAccountException",
                    }
                )
            )["records"]
            self.assertEqual(record["message"], catalog["FRONTEND_ERROR"])
            self.assertEqual(record["status_code"], 503)
            self.assertEqual(record["error_classes"], [kind])
            self.assertNotIn("PrivateAccountException", json.dumps(record))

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
