"""Sólo documentos sintéticos, con texto y operaciones de dibujo reales."""

from decimal import Decimal
from io import BytesIO

from reportlab.pdfgen.canvas import Canvas

from app.services.regulatory_pdf import parse_header_rucs, read_regulatory_pdf


def pdf(*pages: list[str]) -> bytes:
    buffer = BytesIO()
    canvas = Canvas(buffer, invariant=1)
    for lines in pages:
        for i, line in enumerate(lines):
            canvas.drawString(20, 790 - 16 * i, line)
        canvas.showPage()
    canvas.save()
    return buffer.getvalue()


def test_sri_multicolumn_reading_and_page_evidence():
    data = pdf(
        [
            "Servicio de Rentas Internas",
            "Identificación: 1799999999001     Razón Social: Empresa Simulada S.A.",
            "Período Fiscal: NOVIEMBRE DE 2026      Tipo Declaración: ORIGINAL",
            "Fecha de presentación: 02/12/2026",
            "Ventas gravadas tarifa general    401 12,345.60   411 12.345,60    421 0.00 .",
            "CÓDIGO VERIFICADOR    NÚMERO SERIAL   FECHA RECAUDACIÓN  PÁGINA",
            "SRIDEC000001       000001     04-12-2026    1",
        ],
        [
            "(-) Por adquisiciones e importaciones     615 0.00",
            "Casillero 617: Saldo por retenciones  -17,20",
        ],
    )
    reading = read_regulatory_pdf(data)
    assert reading.status == "READABLE" and reading.page_count == 2
    assert {f.key: (f.value, f.page) for f in reading.fields} == {
        "company": ("Empresa Simulada S.A.", 1),
        "ruc": ("1799999999001", 1),
        "authority": ("SRI", 1),
        "period": ("2026-11", 1),
        "filedOn": ("2026-12-02", 1),
        "reference": ("SRIDEC000001", 1),
    }
    assert [(a.code, a.amount, a.page) for a in reading.amounts] == [
        ("401", Decimal("12345.60"), 1),
        ("411", Decimal("12345.60"), 1),
        ("421", Decimal("0.00"), 1),
        ("615", Decimal("0.00"), 2),
        ("617", Decimal("-17.20"), 2),
    ]


def test_ambiguous_amounts_dates_and_periods_are_not_suggested():
    reading = read_regulatory_pdf(
        pdf(
            [
                "RUC: 1799999999001",
                "Fecha de presentación: 31/02/2026",
                "Total 601 103.50",
                "En trámite 602 1,234",
                "Subtotal 603 12oops",
                "Condicional 604 24.00 N/A 605 12.00",
            ],
            ["Total 601 501.38", "Saldos 606 0.00", "Pago 999 9.00%"],
        )
    )
    assert reading.status == "PARTIAL"
    assert [field.key for field in reading.fields] == ["ruc"]
    assert [(a.code, a.amount) for a in reading.amounts] == [("606", Decimal("0.00"))]
    assert any("contradictorias" in w for w in reading.warnings)


def test_mixed_taxpayer_returns_no_metadata_or_amounts():
    assert parse_header_rucs("Identificación del contribuyente: 1799999999001") == {"1799999999001"}
    reading = read_regulatory_pdf(
        pdf(
            ["Identificación: 1799999999001", "Total 601 12.50"],
            ["R.U.C.: 1799999998001", "Razón social: Otro contribuyente"],
        )
    )
    assert reading.status == "MISMATCH"
    assert not reading.fields and not reading.amounts


def test_scan_or_failed_reading_preserves_missing_values():
    for data in (pdf([]), b"%PDF-malformado", b"data"):
        reading = read_regulatory_pdf(data)
        assert reading.status == "UNREADABLE" and reading.warnings
        assert not reading.fields and not reading.amounts
    partial = read_regulatory_pdf(pdf(["RUC: 1799999999001", "Saldo 615 3.00"], []))
    assert partial.status == "PARTIAL" and partial.amounts[0].page == 1


def test_receipt_keeps_data_from_document_without_monetary_fields():
    receipt = read_regulatory_pdf(
        pdf(
            [
                "Superintendencia de Compañías",
                "RUC: 1799999999001",
                "Número de trámite: QA-001",
                "Período fiscal: AÑO 2026",
                "Fecha de presentación: 2026-12-01",
            ]
        )
    )
    assert {field.key: field.value for field in receipt.fields} == {
        "authority": "SCVS",
        "ruc": "1799999999001",
        "period": "2026",
        "filedOn": "2026-12-01",
        "reference": "QA-001",
    }
    assert not receipt.amounts


def test_too_many_pages_is_explicit_and_never_uses_partial_identity():
    reading = read_regulatory_pdf(pdf(*([["Total 615 3.00"]] * 101)))
    assert reading.status == "UNREADABLE" and reading.page_count == 101
    assert reading.amounts == []


def test_merged_returns_of_same_company_do_not_mix_amounts():
    result = read_regulatory_pdf(
        pdf(
            ["RUC: 1799999999001", "Período fiscal: ENERO 2026", "Ventas 401 3.00"],
            ["RUC: 1799999999001", "Período fiscal: FEBRERO 2026", "Compras 500 8.00"],
        )
    )
    assert not result.amounts
    assert any("períodos distintos" in warning for warning in result.warnings)
