# Relevo del historial general de errores — 8 de diciembre de 2026

## Acuerdo con el usuario

El usuario eligió que el otro chat integre y publique. Este chat deja un commit
local preparado y probado. El PR 128 y `release` conservan los cambios fiscales
que publicó la otra sesión. Este chat no publica la ampliación general.

## Integración

- Base exacta: `e0e13c20c7f657333bc87c61d4de3f9e7b75e299` de `release`.
- Copia aislada: `/Users/carlos.diaz/.codex/worktrees/xml-carga-logs-20261208/iaerp`.
- El commit superior contiene sólo la ampliación general. El diagnóstico fiscal
  original ya está en la base compartida.
- La migración `98b5fd612ea3` parte de `ca82147b0f92`, conservando un único head.
  Se ajustó al cambio de migración del receptor que hizo la otra sesión.
- El otro chat puede tomar el commit superior de esta copia con `git cherry-pick`
  desde su checkout de `release`. Comprobar primero que su base sigue incluyendo
  `e0e13c2`; si avanzó con otra migración, revisar otra vez el orden de Alembic.

## Resultado preparado

Administración → Errores reúne API, procesos de fondo, interfaz y cargas XML.
La consulta y exportación usan `operations:read` de la empresa autenticada.
El exportador SSH permite descargar desde el chat metadatos seguros de los
contenedores actuales. La cuenta técnica SRI conserva sus permisos.

Los reportes no guardan documentos, credenciales, mensajes libres de excepción,
URLs recibidas ni stacks. Frontend usa UUID/enums y cuota/deduplicación; API y
worker conservan el resultado original aunque el canal de diagnóstico falle.
Ver [ADR 0033](../adrs/0033-application-error-registry.md).

## Validación y pendientes

Seguridad y QA independientes dieron GO para app/exportador. Antes de alinear
la base pasaron 92 pruebas de interfaz, 34 nuevas PostgreSQL, cuatro regresiones
aisladas y once del exportador. API local real: reporte 202, consulta/descarga
200 y correlación/cabeceras privadas verificadas. La suite completa se interrumpió
al cambiar el responsable de publicación: llevaba 597 correctas y 18 omisiones,
sin fallos; no cuenta como suite completa verde.

Sobre la nueva base pasaron 122 pruebas backend en PostgreSQL (incluidas las
38 del registro general), 28 de panel/captura frontend y once del exportador.
Build y lint frontend, Ruff backend, mypy (193 archivos), OpenAPI y contratos
YAML correctos. El validador completo de migraciones pasó instalación limpia,
downgrade a base, upgrade y comprobación sin deriva; único head `98b5fd612ea3`.
El otro chat ejecutará CI sobre el candidato integrado, actualizará título y cuerpo
del PR según el alcance final y verificará en producción consulta y descarga del
panel. La verificación productiva de la ampliación general sigue pendiente.

Para probar en producción basta un fallo técnico sintético sin alterar documentos
reales, después consultar y descargar la causa con una sesión que ya tenga
`operations:read`. El exportador por SSH sirve como comprobación independiente.
Si no hay sesión válida, completar el ingreso por el flujo normal de la app.

## Integración y comprobación

La copia de integración estaba limpia. El cherry-pick de `f9da5693643308f113b2eea3d1241917728ec6aa` sobre `e0e13c2` produjo `b2bb4b4`. Conservó los cambios de Tributario y la recuperación de retenciones desde listados por RUC. La migración `98b5fd612ea3` sucede a `ca82147b0f92` y es el único head. CI comprobó con PostgreSQL upgrade, downgrade y ausencia de deriva.

El [PR 128](https://github.com/ceduardodch/iaerp/pull/128) integró el historial en main como `b858527`. En el [CI del candidato](https://github.com/ceduardodch/iaerp/actions/runs/48145019096) pasaron 1.337 pruebas de backend y 546 de interfaz, con 30 y 4 omisiones respectivamente. El [flujo de publicación](https://github.com/ceduardodch/iaerp/actions/runs/48148702590) completó el job de Coolify. La aplicación productiva respondió con base de datos, Redis y esquema saludables y sirvió los recursos nuevos de Tributario y Administración. El arranque de la API ejecuta `alembic upgrade head` antes de atender tráfico. Las pruebas de aislamiento, cabeceras, exportación, correlación y límites también se ejecutaron con datos sintéticos en CI.

El [PR 129](https://github.com/ceduardodch/iaerp/pull/129) integró las dos correcciones de revisión como `9044bc4`. La recuperación conserva pendientes los fallos transitorios para un único reintento diferido. El diagnóstico tributario rechaza fechas sin zona horaria antes de consultar PostgreSQL.

La consulta y la exportación productivas devolvieron HTTP 403 a las dos identidades técnicas existentes sin permiso de operaciones. No se amplió ningún permiso. Al invocar el exportador con 48 horas y 5.000 líneas por contenedor, la conexión SSH de esta sesión terminó con código 255 antes de obtener el inventario. No se generó un archivo en ese intento. Las once pruebas locales del exportador sí pasaron. La lectura directa de la tabla alembic_version tampoco estuvo disponible vía SSH.

En la sesión humana de BTOB se abrió Administración → Errores. La consulta y la descarga real respondieron HTTP 200 con JSON y Cache-Control: no-store. El export devolvió Content-Disposition de adjunto. Se probaron filtros API e interfaz y ambas fechas del día. Con los tres registros de la muestra, los controles de paginación de página única estaban deshabilitados. El límite de 5.000 y truncated=false constan en el JSON; el caso de truncamiento y paginación con más de una página se verificó en pruebas automatizadas.

Se provocó una denegación técnica de lectura con un UUID de correlación de prueba. La respuesta 403, la consulta posterior y el JSON descargado mostraron el mismo UUID. Una petición equivalente de otra empresa, con otra correlación, quedó fuera de la consulta y el JSON de BTOB. El archivo de la interfaz contenía solo metadatos del catálogo. El POST frontend de prueba con el cliente limitado devolvió 403; el recorrido productivo positivo de captura se verificó mediante la denegación técnica controlada. Las solicitudes anónimas de consulta y exportación devolvieron 401.

Tributario se comprobó en pruebas específicas de escritorio y móvil cuando únicamente quedaban retenciones por descargar. La comprobación con una cuenta real de la empresa receptora requiere una sesión propia de esa empresa.

El [despliegue de main](https://github.com/ceduardodch/iaerp/actions/runs/48153264379) completó CI y Coolify para `9044bc40f2ebc2e7d3538c6694bb8e22e98392e4`. Los tres XML autorizados de FARCOMED coinciden con los registros preliminares. La pestaña compartida volvió al selector de empresa tras un 502 durante el despliegue, por lo que queda por confirmar su estado final en DATA-CLIP.
