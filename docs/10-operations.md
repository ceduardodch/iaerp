# Operaciones

## Ambientes

- Local: datos sinteticos y servicios en contenedores.
- Release: integraciones sandbox/test y datos no productivos.
- Produccion: Coolify desde `main`, SRI produccion y secretos separados.

No se reutilizan bases, buckets, clients OAuth ni credenciales entre ambientes.

## Salud

- `/health/live`: proceso responde.
- `/health/ready`: dependencias indispensables disponibles.
- `/health/startup`: migraciones y configuracion validas.
- MCP publica salud separada sin exponer tools ni metadatos sensibles.

## Observabilidad

- Logs JSON con timestamp, level, service, tenant pseudonimizado, actor,
  correlation ID y event.
- Metricas: latencia, errores, cola, retries, SRI, email/WhatsApp, tool calls,
  bloqueo de politicas y costo IA.
- Trazas entre REST/MCP, caso de uso, outbox, worker y proveedor externo.
- Alertas por errores sostenidos, cola estancada, autorizaciones pendientes,
  fallos de backup y consumo anomalo.

### Historial general de errores

En la app, abrir **Administración → Errores** con `operations:read`. El panel
consulta la empresa activa y reúne API, procesos de fondo, interfaz y cargas.
Se filtra por fecha y fuente; **Descargar JSON** entrega hasta 5.000 registros
y avisa si hay más. Acotar las fechas para descargar otra ventana.

`GET /api/v1/ops/errors` admite `since`, `until` con zona horaria, `source`
(`API`, `WORKER`, `FRONTEND`, `IMPORT`), `limit` (1–200) y `offset` (0–10.000).
`GET /api/v1/ops/errors/export` usa los mismos filtros de fecha/fuente y responde
con `items`, `truncated`, límite y fecha de corte. Ambos exigen `operations:read`
y envían `Cache-Control: no-store`. El tenant se obtiene del token, no de la URL.

El historial guarda causas de catálogo y metadatos técnicos, sin mensajes libres,
documentos, credenciales ni datos personales. Las correlaciones HTTP aceptan UUID;
una cabecera inválida se sustituye por uno nuevo. Una falla del canal de logs no
cambia la respuesta de la operación. Los fallos globales y los errores locales del
importador se revisan con el exportador del operador descrito abajo; no aparecen
como errores de una empresa sin identidad validada. No modificar los permisos de
la cuenta SRI para leer este historial. [Decisión](adrs/0033-application-error-registry.md).

### Errores de carga tributaria

`GET /api/v1/tax/load-errors` usa la empresa del token y requiere `tax:read`.
Admite `since`, `periodId`, `jobId`, `evidenceId`, `limit` (1–200) y `offset`.
`download=true` devuelve una descarga JSON con `Cache-Control: no-store`.
Cada registro incluye código, mensaje de catálogo, etapa, fecha, correlación
UUID y referencias internas. La correlación del worker es el UUID del trabajo.
No solicitar ni ampliar permisos para descargar logs fuera del alcance aprobado.

El evento JSON `tax.load.failed` conserva las causas sin XML, claves, nombres
ni mensajes libres. Para obtener un diagnóstico de los contenedores actuales
por el acceso SSH del operador:

```sh
python3 scripts/download_load_diagnostics.py --since 48h --output /ruta/privada/errores.json
```

El exportador no cambia el servidor, no guarda logs crudos y crea el archivo
con permisos 0600. Conserva causas conocidas usando el catálogo local, nunca
el mensaje recibido del log. La ventana se limita además por `--tail` y no
incluye contenedores retirados; más líneas de error no significan más incidentes.

Consultar API y JSON cuando un lote aborta: los errores por archivo se guardan
con el lote y se revierten si éste falla después; sus eventos JSON permanecen.
La causa del aborto final se guarda después del rollback. Si la base de datos
no responde, queda el JSON seguro y se mantiene la excepción original.
El previo del lote no escribe historial. No ejecutar reintentos masivos para
reparar una retención ya confirmada: reconciliar primero su evidencia y usar
el reproceso idempotente autorizado. [Decisión](adrs/0032-tax-load-diagnostics.md).

## Backup y restauracion

- PostgreSQL: backup diario y WAL/PITR cuando la infraestructura lo permita.
- MinIO: versionado y replicacion/backup independiente.
- Keycloak: export/configuracion y base respaldada.
- Redis no es fuente de verdad.
- La firma PKCS#12 vive en el bucket privado bajo el prefijo del tenant. Su
  contraseña se cifra con `IAERP_SECRETS_ENCRYPTION_KEY`; rotar esa clave
  exige descifrar y volver a cifrar los secretos antes del cambio.
- RPO objetivo inicial: 24 horas; RTO objetivo: 4 horas.
- Restauracion trimestral en ambiente aislado con evidencia.

Los objetivos se revisan antes de produccion segun criticidad y costo.

## Runbooks

Se prepararan procedimientos para:

- SRI caido o respuesta pendiente.
- Cola detenida o dead-letter creciente.
- Email/WhatsApp rechazado.
- Certificado vencido o comprometido.
- Clave de acceso autorizada pero estado local pendiente.
- Sospecha de fuga entre tenants.
- Agente ejecutando acciones anormales.
- Restauracion y rollback de despliegue/migracion.

## Incidentes

1. Contener: kill switch, revocar tokens o aislar integracion.
2. Preservar evidencia y correlation IDs.
3. Determinar tenants y documentos afectados.
4. Recuperar servicio sin retransmitir efectos desconocidos.
5. Comunicar segun severidad y obligaciones.
6. Crear postmortem con acciones y fechas.

## Despliegue

- CI valida `release` sin desplegarla. Coolify no hace auto-deploy al recibir
  pushes directos; el unico despliegue automatico se solicita desde el job
  protegido de GitHub Actions.
- `main` es la fuente de produccion y dispara el despliegue Coolify una vez que
  todos los jobs de CI terminan correctamente.
- El Environment de GitHub que contiene el token conserva temporalmente el
  nombre historico `staging`; es solo el scope del secreto y no el destino.
- Migraciones se ejecutan como job controlado antes de habilitar nueva version.
- Solo se permite un head Alembic y un job de migracion con lock.
- El rol de migracion es distinto del rol de runtime.
- CI prueba upgrade desde base vacia y desde la version productiva anterior.
- Downgrades destructivos no se ejecutan automaticamente; requieren backup,
  restauracion ensayada y plan compensatorio.
- Cambios incompatibles usan estrategia expand/migrate/contract.
- Rollback de app no revierte automaticamente una migracion destructiva.

### Artefacto MinIO existente en Coolify

El 8 de diciembre de 2026, el despliegue falló al descargar la imagen pública de
MinIO. El [aviso de IBM](https://www.ibm.com/support/pages/minio-image-removal-quay-registry)
documenta el retiro del artefacto de Quay. La versión anterior de IAERP siguió
saludable: el fallo ocurrió antes de reemplazar los servicios.

El servidor actual conserva la imagen por digest:

```text
quay.io/minio/minio@sha256:14cea493d9a34af32f524e538b8346cf79f3321eff8e708c1e2960462bd8936e
```

La inspección de sólo lectura resolvió esa referencia al ID de plataforma
`sha256:69b2ec208575b69597784255eec6fa6a2985ee9e1a47f4411a51f7f5fdd193a9`.
El digest del manifiesto es el valor fijado en Compose; el ID de plataforma sirve
para contrastar la copia inspeccionada, no para sustituir esa referencia.

Antes de publicar, comprobar con `docker image inspect` que el digest exacto existe
en el nodo de destino. Mantenerlo fuera de limpiezas de imágenes. La política
`never` evita descargarlo y requiere esa copia local: no permite preparar un nodo
nuevo por sí sola. Si falta, detener la entrega y restaurar un artefacto confiable
con identidad verificada antes de volver al flujo CI/Coolify.

Se revisaron Docker Compose 5.1.0 y el archivo de despliegue de Coolify 4.7.10,
cuyo hash coincide con la fuente oficial. Su `pull --ignore-buildable` respeta
`pull_policy: never`; su arranque Compose no añade `--pull always`. El cambio
conserva el volumen `iaerp-minio-data`, credenciales, red, puerto y healthcheck.
CI usa su imagen sintética construida desde fuente, aislada de este artefacto.
La consulta de sólo lectura del recurso verificó `build_pack=dockercompose` y
ausencia de comandos personalizados de construcción y arranque: aplica la ruta
por defecto revisada, sin un override que fuerce la descarga.

## Retencion

Antes del piloto se definiran tiempos legales para comprobantes, auditoria,
mensajes, documentos de proveedor y trazas de IA. La configuracion nunca podra
eliminar evidencia fiscal obligatoria.
