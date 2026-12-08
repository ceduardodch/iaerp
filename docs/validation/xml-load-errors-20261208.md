# Historial general y errores de carga XML — 8 de diciembre de 2026

## Alcance

El usuario autorizó reprocesar una evidencia bancaria histórica y mejorar los
logs de carga. El reproceso productivo usó la API existente, la cuenta de la
empresa, preflight de identidad, idempotencia y auditoría. Actualizó el mismo
comprobante y su evidencia, sin crear otro. Se cotejaron los conceptos ISD,
IVA y renta por separado. Los identificadores e importes reales se conservan
en evidencia privada fuera de Git.

La mejora de diagnóstico se preparó en una copia aislada desde `release`.
La publicación por release, PR, main y CI/Coolify fue autorizada después de
la validación local. El restablecimiento de la sesión del importador diario
queda aparte. La copia principal con cambios ajenos queda intacta.

El usuario aclaró después que requiere logs de todo el sistema consultables y
descargables desde la aplicación y este chat. El PR
[128](https://github.com/ceduardodch/iaerp/pull/128) se amplía a ese alcance.
La cuenta técnica SRI conserva sus permisos; no se interpretó la aclaración
como autorización para añadir `tax:read` ni `operations:read`.

## Cambios

- Historial seguro `tax_load_errors` con referencias del tenant autenticado.
- Catálogo de causas y evento JSON `tax.load.failed`, sin contenido del archivo.
- Captura compartida en carga y reingesta REST, reportes REST/MCP, lote y worker.
- Consulta con `tax:read`, paginación y descarga privada del JSON.
- Exportador SSH de sólo lectura que conserva códigos y mensajes locales del
  catálogo y descarta el texto libre recibido.
- Migración `87a4ec501d92` después de `74b1d8c90ea2`.
- Historial general `application_errors`, captura de HTTP, reintentos/fallos
  Celery, despachador y reportes seguros del navegador. Catálogos separados.
- Panel Administración → Errores con fechas Ecuador, origen, páginas y descarga
  JSON; `operations:read`, empresa autenticada, sin mensajes de excepción ni
  payloads de fallos históricos. Exportación limitada y truncamiento explícito.
- Reportes frontend autenticados, deduplicados y con cuota por empresa. No
  conservan mensajes, stacks, documentos, URLs ni identidad del usuario.
- Migración general `98b5fd612ea3` después de `ca82147b0f92`, alineada con
  el receptor fiscal del último `release`.

## Validación de la ampliación general

- 34 pruebas iniciales correctas en PostgreSQL para permisos y dos empresas,
  unión de fuentes, canarios, fechas con zona, paginación, exportación hasta
  5.000, cuota concurrente/deduplicación, HTTP y tenant del evento del worker.
- 70 pruebas de navegador correctas en desktop/móvil: panel, reportes, archivo
  descargado, axe, cambio de empresa, sidebar y Microsoft 365. El foco de
  desconexión Microsoft pasó en ambas vistas sin editar sus aserciones.
- Las 22 pruebas de formularios pasaron después de levantar la API local,
  PostgreSQL y Redis con datos sintéticos y una oportunidad de CRM requerida
  por la prueba de Space. No se cambiaron las aserciones.
- Contra la API local real: reporte frontend 202, consulta 200 y descarga 200;
  correlación, contrato JSON y cabeceras privadas comprobados.
- Once pruebas stdlib correctas del exportador ampliado, incluido catálogo
  leído por AST sin ejecutar código, canarios en texto y metadatos ajenos.
- Migración general: instalación limpia, downgrade/upgrade y `alembic check`
  correctos. Ruff, mypy (192 archivos), OpenAPI y contratos YAML correctos.
- Seguridad independiente: GO sin P0/P1/P2 pendientes. El marcador de preview
  no oculta un HTTP 500 posterior; sinks rotos no sustituyen el fallo original.
- Suite completa ampliada y nueva ejecución CI pendientes al preparar este corte.

El CI del primer candidato fiscal pasó las 1.283 pruebas backend y 520 de
interfaz en ejecuciones separadas. Un job de backend falló al finalizar el
artefacto GitHub (HTML en vez de JSON); otro de interfaz falló en foco móvil
Microsoft 365. Se repitieron los jobs sin debilitar comprobaciones. No se usa
ese candidato anterior como evidencia de publicación de la ampliación general.

## Evidencia local

- 83 pruebas dirigidas correctas en PostgreSQL: historial de errores, XML,
  retenciones ISD, lotes, reportes mensuales y MCP.
- Seis pruebas del exportador correctas: canarios, códigos ajenos, sesión SRI
  y ausencia de falsos positivos en respuestas correctas.
- Ruff, mypy y los contratos OpenAPI/YAML correctos.
- Instalación limpia, downgrade a base, upgrade a head y `alembic check`
  correctos en PostgreSQL 16 aislado.
- Revisión independiente de seguridad: catálogo, secretos, scopes, referencias
  y seis límites de fallo del diagnóstico; sin hallazgos pendientes.
- Revisión independiente de QA: 28 pruebas propias, dos sondas adicionales y
  prueba PostgreSQL del filtro por fecha. El fallo técnico del lector conserva
  `PENDING`; un fallo al abrir el diagnóstico conserva la excepción del SRI.

La corrida completa en PostgreSQL terminó con **1.282 correctas, 30 omisiones
previas y un fallo de salud**: Redis no estaba levantado al comenzar. Se creó
la dependencia local y se repitieron salud y el contrato MCP reforzado: dos
pruebas correctas, sin cambiar aserciones. El chequeo de salud se repitió además
en la misma base de la suite y pasó. No se presenta la primera corrida
como una suite íntegramente verde. CI, publicación y verificación autenticada están autorizadas y pendientes.
El escáner de secretos usa la configuración fijada del repositorio; los
canarios sintéticos quedan anotados en la línea correspondiente, sin ampliar
la configuración ni excluir archivos.

## Límites

Los rechazos por archivo se confirman junto con su lote. Si otro archivo causa
un aborto completo, las filas de ese lote se revierten; los JSON emitidos
conservan cada causa y el historial guarda aparte el aborto final. El previo
no escribe historial. Ver [ADR 0032](../adrs/0032-tax-load-diagnostics.md).

No se declara desplegada la mejora ni se reconstruyen causas antiguas que el
servidor anterior no registró. El importador que pide sesión SRI requiere su
recuperación operativa aparte; esta entrega no cambia sus credenciales.

## Cambio de responsable de publicación

El usuario eligió que el otro chat publique. La ampliación general queda como
un commit local sobre `release` e0e13c2; no se hizo push ni merge desde este chat.
La suite completa en curso se interrumpió con 597 correctas y 18 omisiones, sin
fallos hasta ese punto. El [relevo](system-errors-handoff-20261208.md) detalla
la integración y la comprobación productiva que siguen pendientes.

La integración sobre e0e13c2 pasó 122 pruebas backend PostgreSQL, 28 de interfaz
y once del exportador. Mypy revisó 193 archivos; Ruff, build/lint frontend,
contratos OpenAPI/YAML y el validador completo de migraciones pasaron. Alembic
conserva un único head `98b5fd612ea3`. Estas pruebas no sustituyen el CI ni la
comprobación productiva del chat responsable de publicar.
