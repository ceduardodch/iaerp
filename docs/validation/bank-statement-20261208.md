# Extracto bancario y retenciones históricas · 8 de diciembre de 2026

## Problema y evidencia

La vista previa proponía sustituir un cobro manual por respaldo bancario. El
puente fiscal buscaba las retenciones por autorización y no reconocía las
referencias manuales al mismo número completo de comprobante. La primera
sincronización no podía aplicar otra retención con la factura saldada. Tras el
reverso del efectivo, la segunda sincronización la descontaba de nuevo y el cobro
bancario excedía el saldo. La guarda de sobreaplicación actuaba correctamente.

El diagnóstico de producción fue de sólo lectura: código publicado contrastado
con el candidato, movimientos, identidad del comprobante y hash del XML
custodiado. No se copiaron documentos ni datos personales a fixtures o a esta
evidencia. No se confirmó una conciliación ni se alteraron movimientos reales.

La reproducción sintética con PostgreSQL 17 confirmó una vista previa con un
cruce y el error al aplicarlo; el rollback conservó los movimientos originales.

## Criterios

- Reconocer sólo la identidad documental completa y respaldada por el XML.
- Conservar movimientos, referencias e historial y auditar el reconocimiento.
- No deduplicar por importe ni unir comprobantes distintos.
- Vista previa sin persistencia; confirmación y reintentos sin duplicados.
- Mantener aislamiento por empresa, permisos y guardas de saldo.
- Una retención ambigua requiere revisión antes de prometer un cruce aplicable.

## Validación y entrega

Pruebas dirigidas del implementador: 56 correctas, incluidas 14 nuevas. Cubren el
flujo HTTP de Finanzas con vista previa, confirmación, repetición y nueva clave,
reconocimiento de referencias de 17 y 15 caracteres, auditoría única y conservación
de las dos retenciones originales. Un conflicto conserva el cobro manual y permite
registrar otro abono sano. Las pruebas negativas cubren importes y códigos
distintos, grupo parcial, duplicados, dos autorizaciones, reversos y otra empresa.

Revisión independiente ERP/QA: 81 regresiones bancarias, cuentas por pagar,
retenciones, vista previa y MCP correctas, más 11 casos propios correctos contra
el código congelado. Sin P0/P1 abiertos. No se modificaron pruebas existentes.
La revisión comprobó el aislamiento del vínculo auditado y el rechazo de un nuevo
registro manual de la misma autorización, incluso con saldo suficiente.

Ruff completo y mypy (184 archivos) correctos. El escáner fijado
`detect-secrets==1.5.0` pasó sobre todos los archivos versionados sin cambiar la
línea base. PostgreSQL 17 y Redis 7.4.5 locales sólo contienen datos sintéticos.
La suite completa sigue en curso. Pendientes CI, PR y publicación por Coolify;
ninguna comprobación local sustituye la verificación del servicio publicado.
