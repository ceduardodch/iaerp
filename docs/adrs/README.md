# Architecture Decision Records

Estados permitidos: `Proposed`, `Accepted`, `Superseded`, `Rejected`.

Los ADR iniciales fueron aceptados al cerrar Sprint 0 el 2 de julio de 2026. Una
decision aceptada no se edita para cambiar su resultado; se crea otro ADR que la
sustituya.

| ADR | Decision | Estado |
| --- | --- | --- |
| 0001 | Monolito modular | Accepted |
| 0002 | Keycloak OAuth/OIDC | Accepted |
| 0003 | MCP como adaptador seguro | Accepted |
| 0004 | Precision monetaria | Accepted |
| 0005 | MinIO y secretos fuera de Git | Accepted |
| 0006 | Outbox, Celery y Redis | Accepted |
| 0007 | Un RUC por tenant | Accepted |
| 0008 | Calculo fiscal y redondeo versionado | Proposed |
| 0009 | Tenant activo y compatibilidad OAuth MCP | Proposed |
| 0010 | Enrutamiento de WhatsApp por uso | Accepted |
| 0011 | Expediente legal-comercial y evidencia AWS | Proposed |
| 0012 | Modulo tributario Ecuador (declaraciones y anexos SRI) | Accepted |
| 0013 | Campanas Meta Ads y captura de leads en CRM | Accepted |
| 0014 | CxP operativa y conciliacion bancaria compartida | Proposed |
| 0015 | Clasificaciones analiticas por tenant | Proposed |
| [0019](0019-purchase-tax-classification-rules.md) | Reglas fiscales para facturas recibidas | Proposed |
| [0020](0020-sri-importer-on-b2b.md) | Descarga SRI en b2b con sesiones persistentes | Accepted |
| [0021](0021-received-purchase-cancellation.md) | Anulación local respaldada de facturas recibidas | Accepted |
| [0022](0022-native-ios-client.md) | Cliente nativo iOS por entregas | Accepted |
| [0023](0023-ios-saved-accounts.md) | Cuentas guardadas y desbloqueo local en iPhone | Accepted |
| [0024](0024-ios-production-connection-policy.md) | Conexión iOS y permisos efectivos del piloto | Accepted |
| [0025](0025-ios-durable-draft-recovery.md) | Recuperación durable de un borrador desde iPhone | Accepted |
| [0026](0026-ios-receivables-overview.md) | Resumen móvil de cartera y facturas por mes | Accepted |
| [0027](0027-ios-test-invoice-delivery.md) | Emisión y envío al buzón de pruebas desde iPhone | Pruebas autorizadas |
| [0028](0028-ios-alta-catalogos.md) | Alta de clientes y productos desde el iPhone | Publicación sujeta a revisión y CI |
| [0029](0029-ios-emision-correo.md) | Emisión y correo reales desde el iPhone | Publicación sujeta a revisión y CI |
| [0030](0030-ios-cobranza-individual.md) | Cobranza individual desde el iPhone | Revisión de negocio, UI/UX y QA |

| [0031](0031-microsoft365-mail.md) | Correo Microsoft 365 con reservas de envío y selección por empresa | Accepted para desarrollo; publicación pendiente |

| [0032](0032-tax-load-diagnostics.md) | Causas seguras de errores de carga tributaria | Accepted para desarrollo; publicación pendiente |
