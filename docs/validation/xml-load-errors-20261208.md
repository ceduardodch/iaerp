# Errores de carga XML — 8 de diciembre de 2026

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

## Cambios

- Historial seguro `tax_load_errors` con referencias del tenant autenticado.
- Catálogo de causas y evento JSON `tax.load.failed`, sin contenido del archivo.
- Captura compartida en carga y reingesta REST, reportes REST/MCP, lote y worker.
- Consulta con `tax:read`, paginación y descarga privada del JSON.
- Exportador SSH de sólo lectura que conserva códigos y mensajes locales del
  catálogo y descarta el texto libre recibido.
- Migración `87a4ec501d92` después de `74b1d8c90ea2`.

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
