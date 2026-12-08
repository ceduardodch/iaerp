"""Lectura local de propuestas con procedencia; nunca registra una presentación."""

import re
import unicodedata
from collections import defaultdict
from datetime import date
from decimal import Decimal
from io import BytesIO
from typing import cast

from pypdf import PdfReader

from app.schemas.regulatory import (
    DeclaredAmount,
    FieldKey,
    RegulatoryPdfExtraction,
    RegulatoryPdfField,
)

_LABELS: dict[FieldKey, str] = {
    "ruc": "RUC del contribuyente",
    "company": "Razón social",
    "authority": "Organismo",
    "period": "Período fiscal",
    "filedOn": "Fecha de presentación",
    "reference": "Referencia",
}
_MONTHS = (
    "enero",
    "febrero",
    "marzo",
    "abril",
    "mayo",
    "junio",
    "julio",
    "agosto",
    "septiembre",
    "octubre",
    "noviembre",
    "diciembre",
)
_RUC = re.compile(
    r"(?:\bR\.?U\.?C\.?\s*[:#-]?\s*|\bidentificaci[oó]n\s+del\s+contribuyente\s*[:#-]?\s*"
    r"|(?:^|\n)\s*identificaci[oó]n\s*:\s*)([0-9]{13})(?!\d)",
    re.I,
)
_MARKER = re.compile(
    r"(?P<company>raz[oó]n\s+social|nombre\s+del\s+contribuyente)"
    r"|(?P<period>per[ií]odo\s+(?:fiscal|tributario)|mes\s+fiscal)"
    r"|(?P<filedOn>fecha\s+de\s+(?:presentaci[oó]n|declaraci[oó]n))"
    r"|(?P<reference>(?:n[uú]mero|nro\.?|n[º°])\s+(?:de\s+)?(?:tr[aá]mite|declaraci[oó]n)"
    r"|c[oó]digo\s+verificador|referencia(?:\s+oficial)?)"
    r"|(?P<other>tipo\s+declaraci[oó]n|formulario\s+sustituye|identificaci[oó]n|ruc"
    r"|obligaci[oó]n\s+tributaria|tipo\s+de\s+contribuyente|n[uú]mero\s+serial)",
    re.I,
)
_DATE = re.compile(r"(\d{4}-\d{2}-\d{2}|\d{2}[-/]\d{2}[-/]\d{4})(?:\s+\d\d:\d\d(?::\d\d)?)?")
_FOOTER = re.compile(r"(SRIDEC[A-Z0-9-]+)\s+\d+\s+\d{2}[-/]\d{2}[-/]\d{4}\s+\d+", re.I)
# Require two decimals for unlabelled tabular values. An integer in a PDF table
# can be a field number, year or percentage rather than a monetary value.
_MONEY = r"-?(?:\d{1,3}(?:\.\d{3})+,\d{2}|\d{1,3}(?:,\d{3})+\.\d{2}|\d+[.,]\d{2})"
_PAIR = re.compile(rf"(?<!\S)(\d{{3}})\s+(?:(?:USD|\$)\s*)?({_MONEY})(?!\S)")
_LEADING = re.compile(
    rf"(?:casillero\s+)?(\d{{3}})\s*(?:[-:|]\s*)?\s+(.+?)\s+(?:[:=|]\s*)?"
    rf"(?:(?:USD|\$)\s*)?({_MONEY}|0)",
    re.I,
)


def parse_header_rucs(text: str) -> set[str]:
    return set(_RUC.findall(text))


def _period(value: str) -> str | None:
    normalized = value.lower().replace("setiembre", "septiembre")
    parts = normalized.replace(" de ", " ").split()
    if len(parts) == 2 and parts[0] in _MONTHS and re.fullmatch(r"(?:19|20)\d{2}", parts[1]):
        return f"{parts[1]}-{_MONTHS.index(parts[0]) + 1:02}"
    if re.fullmatch(r"(?:19|20)\d{2}[-/](?:0[1-9]|1[0-2])", value):
        return value.replace("/", "-")
    if re.fullmatch(r"(?:0[1-9]|1[0-2])[-/](?:19|20)\d{2}", value):
        return value[3:] + "-" + value[:2]
    annual = re.fullmatch(r"(?:año\s+)?((?:19|20)\d{2})", normalized)
    return annual[1] if annual else None


def _field_value(key: str, raw: str) -> str | None:
    value = raw.strip(" :#\t")
    if key == "company" and len(value) <= 200 and any(c.isalpha() for c in value):
        return value
    if key == "reference" and re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9./-]{1,149}", value):
        return value
    if key == "period":
        return _period(value)
    if key == "filedOn" and (match := _DATE.fullmatch(value)):
        try:
            parts = [int(p) for p in re.split(r"[-/]", match[1])]
            if match[1][4] != "-":
                parts.reverse()
            return date(*parts).isoformat()
        except ValueError:
            return None
    return None


def _decimal(value: str) -> Decimal:
    if "," in value and value.rfind(",") > value.rfind("."):
        return Decimal(value.replace(".", "").replace(",", "."))
    return Decimal(value.replace(",", ""))


def _row(line: str, page: int) -> list[DeclaredAmount]:
    line = line.replace("|", " ").strip()
    pairs = list(_PAIR.finditer(line))
    entries: list[tuple[str, str]]
    if pairs and not line[pairs[-1].end() :].strip(" ."):
        # Some SRI tables print a dot for each empty column before the box.
        if any(
            line[a.end() : b.start()].strip(" .\t") for a, b in zip(pairs, pairs[1:], strict=False)
        ):
            return []
        label = line[: pairs[0].start()].strip(" .:-")
        entries = [(m[1], m[2]) for m in pairs]
    elif match := _LEADING.fullmatch(line):
        label = match[2].strip(" :-.")
        entries = [(match[1], match[3])]
    else:
        return []
    if not label or len(label) > 240 or not any(c.isalpha() for c in label):
        return []
    # A row with another unassigned currency amount has unclear column ordering.
    if re.search(rf"(?<!\S){_MONEY}(?!\S)", label):
        return []
    result = []
    for code, value in entries:
        amount = _decimal(value)
        if abs(amount) < 10**16:
            result.append(DeclaredAmount(code=code, label=label, amount=amount, page=page))
    return result


def _unreadable(warning: str, count: int = 0) -> RegulatoryPdfExtraction:
    return RegulatoryPdfExtraction(
        status="UNREADABLE", page_count=count, fields=[], amounts=[], warnings=[warning]
    )


def read_regulatory_pdf(data: bytes) -> RegulatoryPdfExtraction:
    if len(data) > 10 * 1024 * 1024 or not data.startswith(b"%PDF-"):
        return _unreadable("Comprueba que sea un PDF de hasta 10 MB.")
    try:
        pdf = PdfReader(BytesIO(data))
        count = len(pdf.pages)
        if not 1 <= count <= 100:
            return _unreadable("La lectura automática admite de 1 a 100 páginas.", min(count, 1000))
        pages = []
        size = 0
        for page in pdf.pages:
            text = page.extract_text(extraction_mode="layout", layout_mode_space_vertically=False)
            size += len(text)
            if size > 600_000:
                return _unreadable("El documento supera el límite de texto para la lectura.", count)
            pages.append(text)
    except Exception:
        return _unreadable("No se pudo leer el PDF. Revisa si está dañado o protegido.")
    fields: dict[FieldKey, dict[str, int]] = defaultdict(dict)
    amounts: dict[str, DeclaredAmount] = {}
    conflicting_codes = set()
    warnings = []
    for page_number, text in enumerate(pages, 1):
        if not text.strip():
            continue
        for ruc in parse_header_rucs(text):
            fields["ruc"].setdefault(ruc, page_number)
        previous = ""
        for raw in text.splitlines():
            if len(raw) > 2500:
                continue
            line = " ".join(unicodedata.normalize("NFC", raw).split())
            markers = list(_MARKER.finditer(line))
            for i, marker in enumerate(markers):
                key = marker.lastgroup
                if key not in ("company", "period", "filedOn", "reference"):
                    continue
                end = markers[i + 1].start() if i + 1 < len(markers) else len(line)
                value = _field_value(key, line[marker.end() : end])
                if value:
                    fields[cast(FieldKey, key)].setdefault(value, page_number)
            if re.search(
                r"\b(servicio de rentas internas|base de datos del sri|sri)\b", line, re.I
            ):
                fields["authority"].setdefault("SRI", page_number)
            if re.search(r"\bsuperintendencia de compa[nñ][ií]as\b", line, re.I):
                fields["authority"].setdefault("SCVS", page_number)
            if re.match(
                r"^(?:municipio de|gobierno aut[oó]nomo descentralizado municipal)\b", line, re.I
            ):
                fields["authority"].setdefault("MUNICIPIO", page_number)
            if previous.startswith("CÓDIGO VERIFICADOR NÚMERO SERIAL") and (
                m := _FOOTER.fullmatch(line)
            ):
                fields["reference"].setdefault(m[1], page_number)
            for item in _row(line, page_number):
                existing = amounts.get(item.code)
                if existing and (existing.label, existing.amount) != (item.label, item.amount):
                    conflicting_codes.add(item.code)
                else:
                    amounts.setdefault(item.code, item)
            previous = line.upper()

    if len(fields["ruc"]) > 1:
        return RegulatoryPdfExtraction(
            status="MISMATCH",
            page_count=count,
            fields=[],
            amounts=[],
            warnings=["Se encontraron varios RUC de contribuyente. Revisa la empresa del PDF."],
        )
    if all(not text.strip() for text in pages):
        return _unreadable(
            "El PDF no tiene texto legible. Revisa el escaneo o un PDF con OCR.", count
        )
    if any(not text.strip() for text in pages):
        warnings.append("Hay páginas sin texto legible. Revisa esas páginas en el PDF original.")
    metadata = []
    conflicting_fields = []
    for key, label in _LABELS.items():
        values = fields[key]
        if len(values) == 1:
            value, number = next(iter(values.items()))
            metadata.append(RegulatoryPdfField(key=key, label=label, value=value, page=number))
        elif values:
            conflicting_fields.append(key)
            warnings.append(f"{label}: se encontraron varios valores. Revisa el original.")
    for code in conflicting_codes:
        amounts.pop(code, None)
    if len(fields["period"]) > 1:
        amounts.clear()
        warnings.append(
            "El PDF contiene períodos distintos. Revisa cada presentación por separado."
        )
    if conflicting_codes:
        warnings.append("Se omitieron casilleros con lecturas contradictorias.")
    if len(amounts) > 150:
        warnings.append("Se muestran los primeros 150 casilleros legibles.")
    if not amounts:
        warnings.append("No se identificaron casilleros monetarios inequívocos.")
    if not fields["ruc"]:
        warnings.append("No se identificó el RUC del contribuyente.")
    return RegulatoryPdfExtraction(
        status="PARTIAL" if warnings else "READABLE",
        page_count=count,
        fields=metadata,
        conflicting_fields=conflicting_fields,
        amounts=list(amounts.values())[:150],
        warnings=warnings,
    )
