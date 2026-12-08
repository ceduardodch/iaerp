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
La suite completa terminó en PostgreSQL 17 con UTF-8: **1.237 correctas y 30
omisiones previas**, en 302,69 segundos. Una primera base local creada con
`SQL_ASCII` había fallado en el límite de longitud de un texto municipal con
tildes; la misma prueba pasó sin cambios con UTF-8 y se repitió toda la suite.
No se cambió ni debilitó esa prueba. Los servicios locales dedicados de prueba
quedaron detenidos.

Los flujos de [release](https://github.com/ceduardodch/iaerp/actions/runs/48119876053)
y del [PR 125](https://github.com/ceduardodch/iaerp/actions/runs/48119919570)
terminaron correctos. El PR también pasó 1.237 pruebas backend, con 30 omisiones
previas, en 260,81 segundos. El cambio se integró como `3e87936` desde el
candidato `565291e`, después del GO independiente ERP/QA. No requiere migración
ni cambia el contrato de respuesta.

El [flujo de producción](https://github.com/ceduardodch/iaerp/actions/runs/48121169076)
pasó backend y seguridad, con 1.237 pruebas correctas y 30 omisiones previas en
403,18 segundos. Coolify falló en la ejecución `xzrflhrtfw3wzpqdmkbw2phq` al intentar
descargar el artefacto público de MinIO: el registro respondió `unauthorized`.
No se sustituyeron los servicios: la aplicación anterior siguió saludable y las
rutas públicas respondieron 200.

La recuperación fija el digest de la imagen oficial que ya existe en el servidor
y usa `pull_policy: never`, conservando la misma imagen y volumen. Se verificaron
la caché exacta, la semántica de Compose 5.1.0 y la fuente de Coolify 4.7.10 contra
el archivo ejecutado, con hash coincidente. El recurso usa Compose sin comandos
personalizados. Detalles y requisito para otro nodo en
[Operaciones](../10-operations.md#artefacto-minio-existente-en-coolify) y
[ADR 0005](../adrs/0005-storage-secrets.md).

Pasaron 28 pruebas Node, con tres nuevas de recuperación, cuatro de aislamiento de
MinIO de CI y validación Compose con valores sintéticos. Los tres controles nuevos
se ejecutan en el job de configuración que condiciona la publicación. Pendientes
CI de la recuperación, Coolify y comprobación del servicio publicado.

## Coordinación e integración

Al preparar el envío, `release` ya contenía el trabajo de lectura de expedientes
del PR 126 (`62614be`). Git rechazó un envío no fast-forward sin sobrescribirlo.
El usuario indicó que pausaría el otro chat y que continuara esta entrega. El
merge `6bb2c32` conserva ambos trabajos y no modifica las tres fuentes bancarias.

Revisión del conjunto: plataforma verificó 94 pruebas, incluidas las 14 bancarias,
y tres sondas de descarga XML y límites de PDF. Dominio/QA verificó 93 pruebas
de expedientes, resúmenes, permisos y banco, con ocho negativos propios. UI pasó
26 recorridos regulatorios y cuatro independientes, build/types y lint. Sin P0/P1
abiertos. El código de aplicación coincide con `62614be`, cuyo backend de CI pasó
1.255 pruebas y 30 omisiones previas. La recuperación sólo cambia la referencia y
política de imagen de MinIO y añade su prueba al job de configuración de despliegue.

Límites de revisión: queda como P2 alinear el nombre accesible «Abrir página» con
el texto visible «Ver pág.» del visor. También se observó como P2 defensivo un
histórico corrupto con año del expediente distinto del período vinculado; las
rutas vigentes no generan esa relación. No se alteraron datos históricos reales.
