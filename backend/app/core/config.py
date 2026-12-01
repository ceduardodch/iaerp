from functools import lru_cache
from typing import Annotated, Literal
from urllib.parse import urlsplit
from uuid import UUID

from pydantic import SecretStr, field_validator, model_validator
from pydantic_settings import BaseSettings, NoDecode, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        case_sensitive=True,
        extra="ignore",
    )

    # `staging` es un entorno online seguro para PRUEBAS: exige OIDC y Postgres
    # como release/production (nunca `/dev/token` abierto ni SQLite), pero SI
    # permite el simulador SRI para poder facturar sin un certificado real ante
    # el SRI. `release`/`production` prohiben el simulador.
    APP_ENV: Literal["development", "test", "staging", "release", "production"] = "development"
    PROJECT_NAME: str = "IAERP"
    API_PREFIX: str = "/api/v1"
    DATABASE_URL: str = "sqlite+aiosqlite:///./iaerp.db"

    AUTH_MODE: Literal["dev", "oidc"] = "dev"
    DEV_JWT_SECRET: str = "development-only-secret-change-before-shared-use"
    OIDC_ISSUER_URL: str = "http://localhost:8080/realms/iaerp"
    OIDC_JWKS_URL: str | None = None
    OIDC_API_AUDIENCE: str = "iaerp-api"
    OIDC_MCP_AUDIENCE: str = "http://localhost:8000/mcp"
    GROK_ANALYSIS_TENANT_IDS: Annotated[frozenset[UUID], NoDecode] = frozenset()
    MCP_SERVER_URL: str = "http://localhost:8000/mcp"
    OIDC_ADMIN_URL: str | None = None
    OIDC_ADMIN_REALM: str = "iaerp"
    OIDC_ADMIN_CLIENT_ID: str | None = None
    OIDC_ADMIN_CLIENT_SECRET: SecretStr | None = None

    CORS_ORIGINS: str = "http://localhost:5173,http://127.0.0.1:5173"
    REDIS_URL: str = "redis://localhost:6379/0"
    MCP_ENABLED: bool = True
    OUTBOX_BATCH_SIZE: int = 50
    OUTBOX_LEASE_SECONDS: int = 60
    OUTBOX_MAX_ATTEMPTS: int = 8
    DISPATCHER_HEARTBEAT_KEY: str = "iaerp:dispatcher:heartbeat"
    DISPATCHER_HEARTBEAT_TTL_SECONDS: int = 15

    # Firma XAdES-BES (ver app/services/signing.py). El certificado de
    # PRUEBA nunca se versiona (backend/certs/ en .gitignore); en dev/test se
    # genera automaticamente si falta, ejecutando
    # scripts/generate_test_certificate.py.
    IAERP_SIGNING_CERT_PATH: str | None = None
    IAERP_SIGNING_CERT_PASSWORD: SecretStr | None = None
    IAERP_SECRETS_ENCRYPTION_KEY: SecretStr | None = None
    # Pendiente 9 de docs/OBSERVABILIDAD_PENDIENTES.md (Sentry/GlitchTip). Vacío
    # (default) = desactivado: app/core/observability.py no debe cambiar de
    # comportamiento ni fallar sin este DSN.
    IAERP_ERROR_DSN: str | None = None
    PUBLIC_APP_URL: str = "http://localhost:5173"
    GOOGLE_CLIENT_ID: str | None = None
    GOOGLE_CLIENT_SECRET: SecretStr | None = None
    GOOGLE_OAUTH_REDIRECT_URI: str | None = None
    MICROSOFT_CLIENT_ID: str | None = None
    MICROSOFT_CLIENT_SECRET: SecretStr | None = None
    MICROSOFT_TENANT_ID: UUID | None = None
    MICROSOFT_OAUTH_REDIRECT_URI: str | None = None
    WHATSAPP_GRAPH_VERSION: str = "v23.0"
    # Evolution se hospeda/controla a nivel de plataforma. Nunca se acepta una
    # URL de backend enviada por un tenant.
    EVOLUTION_API_BASE_URL: str | None = None
    EVOLUTION_API_KEY: SecretStr | None = None
    PUBLIC_API_URL: str | None = None

    # Brevo transporta los AVISOS INTERNOS (docs/NOTIFICATIONS_MODULE_PLAN.md).
    # Es una sola cuenta de plataforma, no una por tenant: la clave nunca llega
    # por HTTP ni se guarda en la base. Sin ella el modulo sigue funcionando
    # con StubEmailSender, que reporta STUBBED y no abre red.
    BREVO_API_KEY: SecretStr | None = None
    BREVO_API_BASE_URL: str = "https://api.brevo.com/v3"
    # Remitente por defecto, sobre el dominio verificado de IAERP. Cada tenant
    # puede cambiar el nombre visible y el responder-a, pero no el dominio: es
    # el unico autenticado en la cuenta (SPF/DKIM).
    BREVO_SENDER_EMAIL: str | None = None
    BREVO_SENDER_NAME: str = "IAERP"
    # Brevo no firma sus webhooks, asi que el secreto viaja en la ruta, igual
    # que el webhook de Evolution (api/crm.py). Sin token configurado el
    # endpoint responde 404 en vez de aceptar cualquier POST.
    BREVO_WEBHOOK_TOKEN: SecretStr | None = None

    # Simulador SRI (ver app/integrations/sri/simulator.py). Solo se monta el
    # router `/sri-sim` si esta habilitado; NUNCA puede habilitarse fuera de
    # development/test (docs/sprints/sprint-02.md, decision 7).
    SRI_SIMULATOR_ENABLED: bool = True
    # Modo de transmision al SRI: `simulator` (in-process, dev/test) o `soap`
    # (cliente real contra los web services del SRI, ver
    # app/integrations/sri/soap.py). El worker elige el cliente segun esto.
    SRI_TRANSMISSION_MODE: Literal["simulator", "soap"] = "simulator"
    # Ambiente SRI para el cliente SOAP: "1" = pruebas (celcer), "2" =
    # produccion (cel). Debe coincidir con el `ambiente` declarado en el XML del
    # comprobante (fiscal settings del tenant).
    SRI_ENVIRONMENT: Literal["1", "2"] = "1"
    # Timeout (segundos) de cada llamada SOAP al SRI.
    SRI_HTTP_TIMEOUT: float = 30.0
    # Overrides opcionales de los endpoints SOAP (para pruebas/mocks). Si son
    # None se usan las URLs oficiales del SRI segun `SRI_ENVIRONMENT`.
    SRI_RECEPTION_URL: str | None = None
    SRI_AUTHORIZATION_URL: str | None = None
    # Identidad central del creador/proveedor de IAERP. No pertenece al tenant
    # emisor ni se acepta desde la UI; la resolución NAC-DGERCGC26-00000027
    # exige su RUC en los comprobantes cuando el SRI publique el campo técnico.
    ELECTRONIC_INVOICING_PROVIDER_NAME: str = "BTOB SAS"
    ELECTRONIC_INVOICING_PROVIDER_RUC: str = "1793113192001"
    # Dataset sintetico para ambientes de prueba compartidos. Debe habilitarse
    # de forma explicita y nunca puede ejecutarse en release/production.
    SYNTHETIC_SEED_ENABLED: bool = False

    # Almacenamiento privado de artefactos (XML firmado, RIDE PDF) en MinIO,
    # ver ADR 0005 y app/services/storage.py. Defaults del compose local.
    MINIO_ENDPOINT: str = "localhost:9000"
    # Endpoint alcanzable por el consumidor final de las URL prefirmadas (el
    # navegador). En Compose el backend habla con MinIO por la red interna
    # (`minio:9000`), pero ese host no resuelve desde el host/navegador; en ese
    # caso se fija a `localhost:9000`. Si es None, se reutiliza MINIO_ENDPOINT
    # (despliegue con un unico host publico).
    MINIO_PUBLIC_ENDPOINT: str | None = None
    # El transporte interno y el publico pueden diferir: en Compose, el API
    # habla HTTP con MinIO dentro de la red privada, mientras el navegador usa
    # HTTPS a traves del proxy publico.
    MINIO_PUBLIC_SECURE: bool | None = None
    MINIO_ACCESS_KEY: str = "iaerp-local"
    MINIO_SECRET_KEY: SecretStr = SecretStr("iaerp-local-password")
    MINIO_SECURE: bool = False
    MINIO_REGION: str = "us-east-1"
    MINIO_DOCUMENTS_BUCKET: str = "iaerp-documents"

    @field_validator("MICROSOFT_TENANT_ID", mode="before")
    @classmethod
    def microsoft_empty_directory(cls, value: object) -> object:
        return None if isinstance(value, str) and not value.strip() else value

    @field_validator("MICROSOFT_OAUTH_REDIRECT_URI")
    @classmethod
    def microsoft_callback_uri(cls, value: str | None) -> str | None:
        if not value:
            return None
        parsed = urlsplit(value)
        if (
            parsed.username
            or parsed.password
            or parsed.fragment
            or parsed.query
            or not parsed.netloc
            or not (
                parsed.scheme == "https"
                or parsed.scheme == "http"
                and parsed.hostname in {"localhost", "127.0.0.1", "::1"}
            )
        ):
            raise ValueError("Microsoft callback requires HTTPS or a local loopback URL")
        return value

    @field_validator("GROK_ANALYSIS_TENANT_IDS", mode="before")
    @classmethod
    def parse_grok_analysis_tenants(cls, value: object) -> object:
        if isinstance(value, str):
            return [part.strip() for part in value.split(",")] if value.strip() else []
        return value

    @field_validator("ELECTRONIC_INVOICING_PROVIDER_NAME")
    @classmethod
    def validate_electronic_invoicing_provider_name(cls, value: str) -> str:
        normalized = value.strip()
        if not normalized:
            raise ValueError("ELECTRONIC_INVOICING_PROVIDER_NAME is required")
        return normalized

    @field_validator("ELECTRONIC_INVOICING_PROVIDER_RUC")
    @classmethod
    def validate_electronic_invoicing_provider_ruc(cls, value: str) -> str:
        normalized = value.strip()
        if not normalized.isascii() or not normalized.isdigit() or len(normalized) != 13:
            raise ValueError("ELECTRONIC_INVOICING_PROVIDER_RUC must contain 13 ASCII digits")
        return normalized

    @model_validator(mode="after")
    def validate_production_security(self) -> "Settings":
        # Entornos endurecidos: nunca auth dev ni SQLite. `staging` se incluye
        # porque es online (accesible fuera de la maquina del desarrollador) y
        # no debe exponer `/dev/token` ni correr sobre SQLite.
        hardened_envs = {"staging", "release", "production"}
        # El simulador SRI solo se prohibe en produccion/preprod real; en
        # `staging` se permite para poder probar el ciclo de facturacion sin un
        # certificado real ante el SRI.
        simulator_forbidden_envs = {"release", "production"}
        if self.APP_ENV in hardened_envs:
            if self.AUTH_MODE == "dev":
                raise ValueError("AUTH_MODE=dev is forbidden outside development/test")
            if self.DATABASE_URL.startswith("sqlite"):
                raise ValueError("SQLite is forbidden outside development/test")
        if self.APP_ENV in simulator_forbidden_envs and self.SRI_SIMULATOR_ENABLED:
            raise ValueError("SRI_SIMULATOR_ENABLED is forbidden in release/production")
        if self.APP_ENV in simulator_forbidden_envs and self.SYNTHETIC_SEED_ENABLED:
            raise ValueError("SYNTHETIC_SEED_ENABLED is forbidden in release/production")
        if self.AUTH_MODE == "dev" and len(self.DEV_JWT_SECRET) < 32:
            raise ValueError("DEV_JWT_SECRET must have at least 32 characters")
        return self

    def cors_origins(self) -> list[str]:
        return [item.strip() for item in self.CORS_ORIGINS.split(",") if item.strip()]


@lru_cache
def get_settings() -> Settings:
    return Settings()
