# ADR 0032 — Causas de errores de carga tributaria

- Estado: Accepted para desarrollo y validación; publicación sujeta a revisión,
  CI y autorización humana.
- Fecha: 2026-12-08, America/Guayaquil.
- Alcance: consultar la causa de errores de carga XML/TXT/ZIP y recuperación SRI.

## Decisión

Usar el mismo servicio de diagnóstico desde REST, MCP y el worker. Cada fallo
produce un evento JSON `tax.load.failed`, con código y mensaje de un catálogo
local, etapa, tipo técnico conocido, correlación UUID y tenant seudonimizado.
No copiar mensajes libres de excepciones ni respuestas SRI, nombres de archivo,
claves de acceso, XML, tokens o URL.

El historial `tax_load_errors` conserva causas seguras e identificadores
internos. El contexto autenticado o el trabajo persistido fija la empresa.
Comprobar las referencias opcionales con ese tenant; las claves foráneas
compuestas impiden enlazar evidencia, documento, período o trabajo ajenos.
El cliente no elige un tenant para leer el historial.

Exponer `GET /api/v1/tax/load-errors` con `tax:read`, filtros por fecha,
período, trabajo y evidencia, y páginas de hasta 200 filas. `download=true`
entrega el mismo JSON como archivo. Los resultados usan `no-store`.
No se agregan scopes, herramientas MCP genéricas, SQL o acceso a archivos.

## Transacciones y reintento

- Guardar el diagnóstico de una operación fallida después de su rollback, en
  una transacción aparte. No abrir esa transacción mientras la carga conserva
  el bloqueo del tenant.
- Los errores por archivo de un lote se guardan con la transacción del lote y
  emiten JSON de inmediato. Si un error posterior aborta el lote, esas filas
  se revierten; los logs JSON conservan los errores anteriores y el historial
  independiente conserva la causa del aborto final. Consultar ambas fuentes.
- El previo de un lote sigue sin escribir datos: comunica los errores en su
  respuesta y en logs; sólo la aplicación confirmada agrega historial.
- Si falla la escritura del diagnóstico, emitir el evento seguro sin sustituir
  la excepción original. No cambiar el reintento por un fallo de observación.
- Un XML inválido o un rechazo de identidad queda fallido. Un fallo técnico
  del lector, red o almacenamiento conserva `PENDING` y propaga la excepción
  para el reintento que ya hace el worker.

## Consecuencias

La migración agrega una tabla; no modifica comprobantes ni repara históricos.
Una retención antigua confirmada sin rubros requiere reproceso explícito de
su evidencia con idempotencia y auditoría. La recuperación SRI conserva su
selección de preliminares y no reenvía documentos para emisión.

El historial no reconstruye fallos anteriores a su publicación. Ante una base
de datos caída, el JSON del proceso es la fuente disponible. El exportador
local filtra los logs de los contenedores actuales por ventana y número de
líneas; no garantiza historia anterior a un despliegue o rotación de logs.

## Validación

Probar catálogo y secretos canario, aislamiento entre empresas, descarga,
referencias ajenas, rollback, idempotencia del lote, error por archivo,
reintento técnico y fallos del propio diagnóstico. Verificar la migración
completa en PostgreSQL, incluido downgrade/upgrade y `alembic check`.
