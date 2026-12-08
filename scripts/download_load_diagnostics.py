#!/usr/bin/env python3
"""Descarga un diagnóstico de logs por SSH, sin modificar el servidor.

Ejemplo: python3 scripts/download_load_diagnostics.py --since 48h --output logs.json
Solo conserva horas, clases conocidas, estados HTTP y causas de catálogo.
Los mensajes, URLs, documentos, credenciales y datos personales se descartan.
Los logs originales se procesan en memoria; nunca se escriben en el disco.
"""

import argparse
import ast
import collections
import datetime as dt
import json
import os
import re
import shlex
import subprocess
from pathlib import Path

PROJECT = "ynfuavditlemyggzzxg5q93jn"
SERVICES = ("api", "worker", "scheduler", "sri-importer")
ERROR = re.compile(r"error|exception|failed|traceback|timeout", re.I)
KNOWN_CLASSES = frozenset(
    {
        "HTTPStatusError",
        "TimeoutError",
        "ConnectionError",
        "RuntimeError",
        "ValueError",
        "TypeError",
        "KeyError",
        "OSError",
        "SQLAlchemyError",
        "IntegrityError",
        "S3Error",
        "InvalidOperation",
        "HTTPException",
        "ValidationError",
        "ReadTimeout",
        "ConnectTimeout",
        "ConnectError",
        "WriteTimeout",
        "PoolTimeout",
        "ReadError",
        "WriteError",
        "RemoteProtocolError",
        "RecoveryEvidenceRejectedError",
        "ParseError",
        "UnexpectedError",
        "Error",
        "RangeError",
        "ReferenceError",
        "SyntaxError",
        "UnknownError",
    }
)
STAMP = re.compile(r"^(\d{4}-\d{2}-\d{2}T[\d:.]+Z)\s+(.*)$")
UUID = re.compile(r"^[0-9a-fA-F]{8}(?:-[0-9a-fA-F]{4}){3}-[0-9a-fA-F]{12}$")
KNOWN_CODES = frozenset(
    {
        "SRI_SESSION_REQUIRED",
        "SRI_CAPTCHA_REQUIRED",
        "SRI_ACCOUNT_LOCKED",
        "SRI_MFA_REQUIRED",
        "SRI_AUTHENTICATION_REJECTED",
        "SRI_LOGIN_NOT_COMPLETED",
        "SRI_PROFILE_REQUIRED",
        "SRI_QUERY_NO_RESPONSE",
        "SRI_UNEXPECTED_ORIGIN",
        "SRI_CREDENTIAL_FIELD_MISMATCH",
        "SRI_LOGIN_PAGE_CHANGED",
        "SRI_LOGOUT_FAILED",
        "SRI_MONTH_SELECTION_CHANGED",
        "SRI_DOWNLOADED_REPORT_EMPTY",
        "IAERP_SRI_CREDENTIALS_INVALID",
        "IAERP_ACCOUNT_FILE_REQUIRED",
        "IAERP_ACCOUNT_FILE_PERMISSIONS_INVALID",
        "SRI_DISPLAY_PROCESS_FAILED",
    }
)


def _literal_causes(relative_path):
    """Lee solo el diccionario literal del catálogo local, sin importar la app."""
    path = Path(__file__).resolve().parents[1] / relative_path
    tree = ast.parse(path.read_text(encoding="utf-8"))
    for node in tree.body:
        if isinstance(node, ast.Assign) and any(
            isinstance(target, ast.Name) and target.id == "MESSAGES"
            for target in node.targets
        ):
            value = ast.literal_eval(node.value)
            if isinstance(value, dict) and all(
                isinstance(k, str) and isinstance(v, str) for k, v in value.items()
            ):
                return value
    raise RuntimeError("No se encontró el catálogo seguro de causas")


def application_causes():
    """Catálogo de las cargas tributarias, separado del registro general."""
    return _literal_causes("backend/app/services/tax/load_errors.py")


def general_application_causes():
    """Catálogo general: API, worker e interfaz. No ejecuta código de la app."""
    return _literal_causes("backend/app/services/application_errors.py")


def summarize(raw):
    causes = application_causes()
    general_causes = None
    records = []
    counts = collections.Counter()
    lines = raw.splitlines()
    for line in lines:
        match = STAMP.match(line)
        timestamp, body = match.groups() if match else (None, line)
        structured = None
        try:
            candidate = json.loads(body[body.find("{") :]) if "{" in body else None
            if isinstance(candidate, dict):
                structured = candidate
        except (ValueError, TypeError):
            pass
        level = str((structured or {}).get("level", "")).lower()
        status = str((structured or {}).get("status", ""))
        error_level = level in ("error", "critical", "warning", "warn")
        if structured:
            relevant = error_level or status in (
                "ATTENTION",
                "FAILED",
                "CAPTCHA_REQUIRED",
            )
        else:
            relevant = bool(ERROR.search(body))
        if not relevant:
            continue
        if structured:
            supplied_class = structured.get("error_type", structured.get("event"))
            classes = (
                [supplied_class]
                if isinstance(supplied_class, str) and supplied_class in KNOWN_CLASSES
                else []
            )
        else:
            classes = sorted(
                set(re.findall(r"\b[A-Z][A-Za-z]{1,70}\b", body)) & KNOWN_CLASSES
            )
        counts.update(classes)
        record = {"timestamp": timestamp}
        if classes:
            record["error_classes"] = classes
        statuses = re.findall(r'HTTP/[12](?:\.\d)?[" ]+([45]\d\d)\b', body)
        if statuses:
            record["http_statuses"] = sorted(set(map(int, statuses)))
        if structured:
            source = structured.get("source")
            stage = structured.get("stage")
            event = structured.get("event")
            if event in ("app.error", "tax.load.failed"):
                record["event"] = event
            if level in ("error", "critical", "warning", "warn"):
                record["level"] = level
            if source in (
                "XML_RECOVERY",
                "EVIDENCE_UPLOAD",
                "EVIDENCE_INGEST",
                "RECEIVED_REPORTS",
                "BULK_APPLY",
                "BULK_PREVIEW",
                "API",
                "WORKER",
                "FRONTEND",
            ):
                record["source"] = source
            if stage in ("parse", "validation", "storage", "ingest", "authorization"):
                record["stage"] = stage
            code = structured.get("error_code")
            selected_causes = causes
            if event == "app.error":
                if general_causes is None:
                    general_causes = general_application_causes()
                selected_causes = general_causes
            if isinstance(code, str) and code in selected_causes:
                record["error_code"] = code
                # Usar el texto local; nunca copiar el mensaje recibido del log.
                record["message"] = selected_causes[code]
            http_status = structured.get("status_code", structured.get("http_status"))
            if type(http_status) is int and 100 <= http_status <= 599:
                record["status_code"] = http_status
            error_id = structured.get("error_id")
            if isinstance(error_id, str) and UUID.fullmatch(error_id):
                record["error_id"] = error_id
            if status in ("ATTENTION", "FAILED", "CAPTCHA_REQUIRED"):
                record["status"] = status
            company = structured.get("company")
            if company in ("btob", "data-clip", "lexcode", "ana-karina"):
                record["company"] = company
            cid = structured.get("correlation_id")
            if isinstance(cid, str) and UUID.fullmatch(cid):
                record["correlation_id"] = cid
        tokens = re.findall(r"\b[A-Z][A-Z0-9_]+\b", body)
        codes = sorted(
            {
                token
                for token in tokens
                if token in KNOWN_CODES
                or re.fullmatch(
                    r"IAERP_(?:TOKEN|PROCESS|TENANT_PREFLIGHT|SRI_CREDENTIALS)_FAILED_[45]\d\d",
                    token,
                )
            }
        )
        if codes:
            record["error_codes"] = codes
        # Una línea sin causa estructurada sigue siendo un indicio, no un evento único.
        records.append(record)
    records.sort(key=lambda r: r["timestamp"] or "")
    return {
        "inspected_lines": len(lines),
        "matched_error_lines": len(records),
        "error_class_line_counts": dict(counts),
        "records": records,
    }


def remote(host, args, timeout=45):
    command = shlex.join(args)
    result = subprocess.run(
        ["ssh", "-o", "BatchMode=yes", "-o", "ConnectTimeout=10", host, command],
        capture_output=True,
        text=True,
        timeout=timeout,
    )
    if result.returncode:
        # stderr puede contener secretos; no incluirlo en errores ni archivos.
        raise RuntimeError(f"Falló la consulta remota (salida {result.returncode})")
    return result.stdout + result.stderr


def collect(host, since, tail):
    inventory = remote(host, ["docker", "ps", "--format", "{{.Names}}"])
    names = [n for n in inventory.splitlines() if re.fullmatch(r"[a-zA-Z0-9_.-]+", n)]
    services = {}
    for service in SERVICES:
        matches = [n for n in names if n.startswith(f"{service}-{PROJECT}-")]
        entries = []
        for name in matches:
            raw = remote(
                host,
                [
                    "docker",
                    "logs",
                    "--since",
                    since,
                    "--timestamps",
                    "--tail",
                    str(tail),
                    name,
                ],
            )
            entries.append({"container": name, **summarize(raw)})
        services[service] = {"running_containers": len(matches), "logs": entries}
    return {
        "schema_version": 1,
        "collected_at": dt.datetime.now(dt.timezone.utc).isoformat(),
        "since": since,
        "tail_limit_per_container": tail,
        "limitations": [
            "Solo contenedores actuales; puede faltar historia tras un despliegue.",
            "El límite de líneas puede truncar la ventana.",
            "Líneas de error no equivalen a incidentes únicos.",
            "Fallos capturados sin logs no aparecen aquí.",
            "No conserva mensajes libres ni documentos.",
        ],
        "services": services,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--host", default="b2b-server")
    parser.add_argument("--since", default="48h")
    parser.add_argument("--tail", type=int, default=10000)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    if not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9_.@-]*", args.host):
        parser.error("Host SSH no válido")
    if not re.fullmatch(r"[1-9]\d{0,3}[hms]", args.since):
        parser.error("Usa una ventana como 48h, 30m o 300s")
    if not 1 <= args.tail <= 50000:
        parser.error("--tail debe estar entre 1 y 50000")
    report = collect(args.host, args.since, args.tail)
    args.output.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    # No seguir enlaces ni sobrescribir un diagnóstico previo.
    fd = os.open(args.output, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, "w") as file:
        json.dump(report, file, ensure_ascii=False, indent=2)
        file.write("\n")
    print(f"Diagnóstico guardado: {args.output}")


if __name__ == "__main__":
    main()
