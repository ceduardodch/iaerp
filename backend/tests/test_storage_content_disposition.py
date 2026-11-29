from datetime import timedelta
from typing import cast

from minio import Minio

from app.services.storage import _presigned_download_url_sync


class FakeMinio:
    def __init__(self) -> None:
        self.response_headers: dict[str, str] | None = None

    def presigned_get_object(
        self,
        bucket_name: str,
        object_key: str,
        *,
        expires: timedelta,
        response_headers: dict[str, str] | None,
    ) -> str:
        self.response_headers = response_headers
        return "https://documents.example.test/signed"


def test_presigned_pdf_url_can_use_inline_content_disposition() -> None:
    client = FakeMinio()

    url = _presigned_download_url_sync(
        cast(Minio, client),
        bucket_name="documents",
        object_key="tenant/ride.pdf",
        expiry=timedelta(minutes=5),
        file_name="FACTURA-001.pdf",
        content_type="application/pdf",
        content_disposition="inline",
    )

    assert url == "https://documents.example.test/signed"
    assert client.response_headers == {
        "response-content-disposition": 'inline; filename="FACTURA-001.pdf"',
        "response-content-type": "application/pdf",
    }


def test_presigned_download_preserves_accented_display_name() -> None:
    client = FakeMinio()
    _presigned_download_url_sync(
        cast(Minio, client),
        bucket_name="documents",
        object_key="tenant/original.pdf",
        expiry=timedelta(minutes=5),
        file_name='Declaración "enero".pdf',
        content_type="application/pdf",
        content_disposition="attachment",
    )
    assert client.response_headers is not None
    assert client.response_headers["response-content-disposition"] == (
        'attachment; filename="Declaraci_n _enero_.pdf"; '
        "filename*=UTF-8''Declaraci%C3%B3n%20%22enero%22.pdf"
    )
