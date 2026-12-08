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
