# 🚦 COORDINACIÓN ENTRE IAs — LEER ESTO PRIMERO

> **Toda IA (Claude, ChatGPT/Codex, z.ai, etc.) DEBE leer este archivo ANTES de
> tocar nada.** Existe porque hubo varias sesiones de IA trabajando el mismo
> repo a la vez y se pisaron: trabajo rehecho dos veces, un sprint marcado
> "SKIPPED" mientras otra sesión lo completaba, y tests borrados/debilitados
> para forzar el CI en verde. Este doc evita que se repita.

## 15 diciembre 2026 · IAERP web

- **15 de diciembre · Segunda revisión web.** Sobre el PR #133 publicado por Coolify (68b6bf5, 566 pruebas de navegador), se unifican las listas, la mora por cuotas, las excepciones en Compras y el catálogo compacto. El tablero tributario expone documentedPurchasesBase y documentaryDifference en el año y en cada mes, con datos históricos al consultar. Sin reclasificación masiva ni modificación del 104. Verificar ambas suites de navegador en CI y comprobar el despliegue antes de cerrar. La comprobación web con sesión humana continúa pendiente.

Revisión de Resumen, navegación, Compras y Tributario sobre main 61802a6. QA local con datos de prueba. La validación completa de navegador queda a cargo de CI y la comprobación autenticada de producción sigue pendiente. Sin cambios de datos ni migraciones.

**Última actualización:** 2026-12-08 (America/Guayaquil)

**Cierre del 8 de diciembre.** Historial general de errores y recuperación de
retenciones publicados en producción (PR #128 y #129, aplicación `9044bc4`).
El panel y la descarga se verificaron en BTOB. El exportador SSH y la comprobación
final de las tres retenciones en DATA-CLIP se detallan en el
[relevo](docs/validation/system-errors-handoff-20261208.md).

> **Antecedente (2026-07-23):** plan UI/UX (Sprints 1-9) **completo**; además
> cliente **SRI real** (`SoapSRIClient`) e integración **Gmail** listos en código.
> CI verde en `release`. En preparación de **go-live** — lo pendiente depende del
> operador (cert `.p12`, OAuth de Google, certificar contra celcer, migración).
> Detalle en [`docs/STATUS.md`](docs/STATUS.md) (fuente de verdad).

---

## 1. Reglas de oro (obligatorias)

1. **Una sola sesión de IA activa a la vez sobre el repo.** Si ves señales de
   otra sesión trabajando (commits recientes de minutos atrás, archivos
   cambiando bajo tus pies), PARA y coordina con el humano.
2. **`git fetch` + revisar antes de tocar.** Nunca empieces sin sincronizar con
   el remoto. Si tu copia difiere de `origin`, resuélvelo antes de editar.
3. **Commit y push EN CUANTO algo esté verde.** No acumules trabajo grande sin
   commitear: es lo que se pierde en las colisiones. Trabaja en incrementos
   pequeños y súbelos pronto.
4. **Espera el CI verde antes del siguiente push grande.** No apiles pushes
   sin verificar; deja el pipeline sano para la siguiente sesión.
5. **PROHIBIDO hacer trampa con los tests.** Nunca borres ni debilites una
   aserción para "desbloquear el CI". Si un test falla: (a) arregla la app si
   es bug real, o (b) corrige el selector/tolerancia del test si quedó
   desactualizado, PRESERVANDO su intención. Si no puedes decidir, déjalo
   fallando y avísalo. (Ya pasó: se gutearon `forms-keyboard.spec.ts`,
   `sidebar-collapsible.spec.ts` y se debilitó `wcag-audit.spec.ts`.)
6. **No trabajen dos IAs sobre los mismos archivos/carpetas.** Si hay que
   paralelizar, dividan por área (ver tabla de abajo) y confírmenlo aquí.

## 2. 🔒 Quién está trabajando AHORA (actualizar al entrar/salir)

| Sesión / IA | Estado | Área / archivos | Desde |
| --- | --- | --- | --- |
| Codex (registro general de errores) | Relevo local; el otro chat publica por decisión humana | Copia aislada `.codex/worktrees/xml-carga-logs-20261208/iaerp`. API/worker/interfaz/panel/descarga implementados; seguridad y QA GO. Base `release` e0e13c2 preservada; migración general encadenada a ca82147b0f92, sin crear ramas. Exportador real desde chat verificado; cuenta SRI sin nuevos permisos. Este chat entrega commit local y guía `docs/validation/system-errors-handoff-20261208.md`; la otra sesión integra, ejecuta CI y verifica producción. Sin push, merge ni despliegue de la ampliación general desde este chat. Copia principal intacta. | 2026-12-08 |
| Codex (extracto bancario y retenciones históricas) | Publicado y verificado | PR #125 y #126, main `181f6c5`. Trabajo de Expedientes `26d3df8` conservado tras coordinación humana. Revisión conjunta: 94 plataforma, 93 dominio/banco y 32 UI correctas; sin P0/P1. CI: 1.255 backend, 520 interfaz y nueve jobs correctos en intento 2 (OIDC repetido por timeout de red). Coolify `crzg4uhwdbgibij0anhicrp7` terminó; MinIO reutilizó el digest verificado con `never`. Servicios saludables, código bancario y recursos web comprobados. XML real contrastado sólo en lectura: identidad única y dos retenciones exactas, sin confirmar el extracto ni alterar movimientos. La caché exacta de MinIO es requisito de otro nodo. Copia aislada `.codex/worktrees/bank-statement-20261208/iaerp`; trabajo ajeno preservado. | 2026-12-08 |
| Codex (listados anuales, Tributario y Expedientes) | Publicado y verificado | PR #122; concurrencia CI corregida en #123. Aplicación `40ecf9d`. 1.223 backend y 512 interfaz correctos; revisiones independientes. Nueve jobs del flujo 46943814359 correctos, incluido Coolify; cancelación global tardía por reintento viejo de GitHub, detenido antes de duplicar publicación. Salud, esquema, rutas y recursos web nuevos verificados. Servicios saludables. Facturas/Compras anuales, matriz 104 y Expedientes con varios PDF y borrado sólo de contenedores vacíos. Copia principal con trabajo ajeno intacta. | 2026-12-02 |
| Codex (Microsoft 365) | Publicado y conectado | PR #120, `d461522`; revisiones independientes y CI de candidato verdes: 1.188 backend (30 omitidas), frontend/acceso y 84 regresiones finales. Consentimiento administrativo autorizado por Carlos y concedido para cuatro permisos delegados. El usuario corrigió el Value en Production; verificación de sólo lectura sin exponer secretos. Intento 4 de publicación cortado con código 255 durante arranque, web temporalmente 502; recuperación por el mismo job CI/Coolify, intento 5 correcto (`vz5dai4eishkl1t7d5kyl96b`). Salud, esquema, API y web públicos correctos. OAuth real conectó el buzón migrado; Microsoft activo, Google desconectado para usuario/empresa. Lectura: 111 conversaciones, 0 actividades nuevas. El 2 de diciembre el usuario autorizó la prueba y después confirmó recepción. Evidencia de entrega: confirmación del usuario; consulta independiente de Outlook sin coincidencia identificada. El agente no disparó otro envío ni emisión fiscal. Guía aclara Value frente a Secret ID y Production frente a Preview. Copia principal intacta. | 2026-12-01 |
| Codex (MCP de Tributario) | Validación de entrega | Resumen mensual de solo lectura, control de empresa y permiso fiscal delegado. | 2026-11-27 |
| Codex (Compras y servicios digitales del exterior) | Validado localmente | Compras, vencimiento manual, Tributario y prueba del período de pago. Pendientes la publicación y la revisión del registro en producción. | 2026-11-27 |
| Codex (ISD recibido) | Validado localmente | Tributario, Cartera y expediente web. Migración `6f04a29d8b37` sobre `b43a137c928f`. Revisión fiscal, de plataforma y de QA. Pendiente publicación. | 2026-11-26 |
| Codex (Cobranza individual iOS) | Candidato 0.8.0 (11) | Recordatorio individual, promesa y vencimiento por cuota. Pruebas con PostgreSQL, buzón sintético e iPhone simulado. [Estado](docs/STATUS.md). | 2026-11-19 |
| Codex (cartera web y móvil) | Publicado y verificado, PR #111 | Cuentas vigentes, importes y antigüedad contrastados en producción. [Estado](docs/STATUS.md). | 2026-11-19 |
| Codex (iOS, emisión real y correo) | Probado en producción, PR #110 | Versión 0.7.0 (10) instalada y abierta en el iPhone. La prueba del usuario obtuvo autorización SRI y aceptación del correo con RIDE y XML. [Estado](docs/STATUS.md). | 2026-11-19 |
| Codex (iOS, emisión y correo de pruebas) | Catálogos integrados en main, PR #109 | Negocio, UI/UX y QA aprobaron. Pasaron 186 pruebas iOS en el Mac y en GitHub. El ensayo por cable con datos sintéticos capturó un RIDE y un XML. Producción tiene los dos permisos de catálogo. 0.6.1 (9) instalada en el iPhone 14 Pro, con la bienvenida de producción y las ayudas de facturación revisadas. Carlos probará el recorrido en BTOB-SAS. [Estado](docs/STATUS.md). | 2026-11-19 |
| Codex (iOS, conexión IAERP) | Inicio y facturas por mes revisados e integrados en main · PR #108 | 0.5.0 (7), 154 pruebas locales y 154 en CI. Coolify publicó el servidor y se verificó el permiso iOS. El 19 de noviembre se confirmó la instalación y apertura en el iPhone 14 Pro. Pendiente prueba funcional de Carlos. [Backlog y prueba física](docs/backlog/ios-evaluacion-2026-11-18.md). | 2026-11-18 |
| Codex (Compras SRI, reglas y MCP) | ✅ EN PRODUCCIÓN | Anular directo en fila, PR #105 e8b4fc0, CI/Coolify 44181463258 verdes; 416 E2E y revisión frontend/a11y GO. API/MCP/perfiles b2b verificados. Registro real pendiente de respaldo SRI; lote CAPTCHA sigue diferido por el usuario. | 2026-11-17 |
| Expertos de este hilo (anulaciones, autorizadas) | ✅ REVISADO | Backend/frontend congelados. ERP aprobó sólo operación cancelada; padre verifica y publica el ajuste. | 2026-11-17 |
| Codex (abonos y retenciones) | ✅ EN PRODUCCIÓN | PR #96, `a006e9b`. Revisión fiscal y QA, CI `43107830288` y Coolify verdes. API y web sirven la revisión de abonos. | 2026-11-11 |
| Codex (logo RIDE) | ✅ EN PRODUCCIÓN | PR #95, revisión `f4f34e3`, CI y Coolify `43075404995` verdes. Logo propio ampliado y centrado, encabezado sin marca por defecto. Portal y API sanos. | 2026-11-11 |
| Codex (este hilo, Cartera y retenciones) | ✅ EN PRODUCCIÓN | PR #84, `ad042fc` en main/release; CI/Coolify verdes, API/web sanos. 80 pruebas PostgreSQL, 42 E2E y revisión fiscal/plataforma/QA GO. BTOB aplicó 5 retenciones, 6 pendientes; cobro neto preparado y cancelado sin efectivo. MinIO CI desde fuente oficial; producción sin cambios de almacenamiento. Notificaciones y scripts SRI fuera. | 2026-10-13 |
| Claude (orquestador) | ⚪ obsoleta (2026-08-29) | Calidad de tests a11y RESTAURADA; Sprint 4 se completó después por Codex. Fila marcada 🟢 durante más de un mes con decenas de sesiones cerradas encima: ya no bloquea a nadie | 2026-07-21 |
| Codex (GPT-5.6, vía Claude) | ⚪ detenido | Se colgó por `approval_mode="approve"` en modo no interactivo; para usarlo hay que invocarlo con `--full-auto`/`-a never`. Alcanzó a hacer 2 mejoras menores (auth.tsx, ErpModal.tsx) que se conservaron | 2026-07-21 |
| Codex (este hilo) | ✅ COMPLETA | Conciliación bancaria por período: evidencia subida reemplaza cobro manual sin referencia mediante reverso auditable; julio primero | 2026-08-02 |
| Codex (este hilo, consolidación final) | ✅ COMPLETA | Contratos simples + tolerancia documental de 0.01 + remitente Gmail por alias, unidos y validados para `main` | 2026-08-02 |
| Codex (este hilo, dashboard/compras) | ✅ COMPLETA | Evolución mensual de ventas, corte compras vs ventas/IVA preliminar y vista Compras desde XML | 2026-08-02 |
| Codex (este hilo, corrección) | ✅ COMPLETA | HTTP 500 al confirmar banco, retención SRI 1.0 y envío manual de factura con RIDE + XML; validación local verde | 2026-08-02 |
| Codex (este hilo, históricos) | ✅ COMPLETA | Fecha documental de retenciones, reproceso seguro y conciliación de meses anteriores; validación local verde | 2026-08-02 |
| Codex (este hilo, entrega fiscal) | ✅ COMPLETA | Correo de factura con plantilla, plazo, RIDE + XML y Tributario agrupado por documento | 2026-08-02 |
| Codex (este hilo, contratos simples) | ✅ COMPLETA | Contratos, evidencia Gmail/PDF, preparación de cobros y opt-in de cobranza; validación local verde | 2026-08-02 |
| Codex (este hilo, factura histórica PDF) | ✅ COMPLETA | RIDE Sky como venta histórica para Facturas/reportes, con XML faltante y sin efecto en ATS, IVA o Cartera | 2026-08-03 |
| Codex (este hilo, CxP) | ✅ COMPLETA | PR #31: fix de aging agregado; saldadas/anuladas muestran `—` y las abiertas usan el cálculo del servidor; nueva CI y revisión pendientes | 2026-08-05 |
| Codex (este hilo, scopes CxP) | 🟡 LISTA PARA REVISIÓN | Corrige `403 payables:read`: scopes OIDC web, despliegue de cambios Keycloak y E2E PKCE hasta Compras; falta revisión independiente e integración | 2026-08-05 |
| Codex (este hilo, campañas Meta) | ✅ EN MAIN | Preparar/activar/pausar por outbox con reintentos; corte y tope por tenant; variantes, Insights, webhook firmado con cuota durable, historial, atribución y calificación; pendiente Meta real y publicación autorizada | 2026-08-04 |
| Claude (envío CRM) | ✅ EN MAIN | El modal del kanban ya despacha el correo por `/messages` y agenda el seguimiento; cierre del recordatorio por endpoint propio | 2026-08-05 |
| Codex (este hilo, agente CRM) | ✅ OPERATIVA | PR #33 en producción; cuenta `Claude CRM BTOB` emitida con `leads:read/write`, escritura automática habilitada, secreto local `0600` y lectura real validada | 2026-08-10 |
| Codex (este hilo, menú UI/UX) | 🚀 EN PROMOCIÓN | Menú agrupado en desktop y panel lateral accesible hasta 960 px; pruebas responsive, foco, teclado y WCAG verdes; publicación autorizada hacia `main` | 2026-08-11 |
| Codex (este hilo, clasificaciones) | 🟡 LISTA PARA REVISIÓN | Corrige el default PostgreSQL ausente que revertía toda alta y disfrazaba el fallo como 409; separa unique de otros IntegrityError, mejora 409/422 y valida migración + asyncpg reales; publicación autorizada | 2026-08-12 |
| Codex (este hilo, cobranza) | 🚀 EN PROMOCIÓN | Habilitación por cuenta desde Cartera para facturas ya emitidas; mensajes claros, tenant, idempotencia, auditoría y WCAG validados; publicación autorizada hacia `main` | 2026-08-17 |
| Codex (este hilo, revisión compras SRI) | 🚀 EN PROMOCIÓN | Bandeja SRI primero: decisión tributaria, pago y tags en un solo guardado; fechas desconocidas y agendas reconciliadas; dos revisiones GO; publicación autorizada sin mezclar CRM/action queue | 2026-08-18 |
| Codex (este hilo, revisión masiva SRI) | 🚀 EN PROMOCIÓN | Selección múltiple accesible y caso de uso masivo para clasificar uso tributario, pago y tags sin borrar datos existentes; dos revisiones GO y publicación autorizada | 2026-08-18 |
| Codex (este hilo, proveedor en RIDE) | ✅ EN MAIN | Muestra BTOB SAS y RUC del proveedor en RIDE nuevos; XML, firma y documentos históricos quedan intactos; PR #41, CI, Coolify y salud pública verdes | 2026-08-20 |
| Codex (este hilo, alta rápida en factura) | ✅ EN MAIN | Nueva factura: crear cliente y producto sin salir; editar nombre/dirección fiscal desde factura y Empresa; PR #43, CI, Coolify y salud pública verdes | 2026-08-20 |
| Codex (este hilo, notas de crédito recibidas) | ✅ EN MAIN | Enlace seguro XML/TXT con la factura modificada, rebaja CxP idempotente y notas tipo 04 válidas en IVA/ATS; PR #46, CI `32508035636`, Coolify y salud pública verdes | 2026-08-21 |
| Codex (este hilo, compras IVA desde TXT) | ✅ EN MAIN | Comprobantes TXT sin desglose quedan preliminares; IAERP muestra el total pendiente sin inventar casilleros. PR #48, CI `32517346780`, Coolify y salud pública verdes | 2026-08-21 |
| Codex (este hilo, desglose IVA + recuperación XML SRI) | ✅ EN MAIN | Tributario bloquea cifras parciales, separa bases por tarifa y completa XML por clave con el SRI; PR #50, CI `32525550098`, Coolify, salud y paquete web públicos verdes | 2026-08-21 |
| Codex (este hilo, recuperación SRI persona natural) | ✅ EN MAIN | Homologa cédula del receptor con el RUC del tenant solo para persona natural válida; cubre factura, nota de crédito y retención desde reportes múltiples; PR #52, CI, Coolify y salud pública verdes | 2026-08-21 |
| Codex (este hilo, avance fiscal anual) | ✅ EN MAIN | Tributario en pestañas; avance acumulado hasta el mes elegido, compras clasificadas y retenciones separadas, con avisos de respaldo; PR #53, CI, Coolify y salud pública verdes | 2026-08-21 |
| Codex (este hilo, anual en dashboard) | 🚀 EN PROMOCIÓN | Corrige la omisión del resumen anual en el dashboard principal; muestra resultado, retenciones y compras pendientes, y abre directo el detalle anual; lint/build y 28 recorridos escritorio/móvil verdes; publicación a `main` autorizada | 2026-08-22 |
| Codex (este hilo, uso fiscal dinámico) | 🟡 LISTA PARA REVISIÓN | Separa deducible/no deducible ante SRI de gasto real/solo tributario interno; dashboard y Compras filtran ambos, usan tags por proyecto y corrigen en línea sin alterar periodos declarados; migración PostgreSQL, backend, móvil, WCAG y zoom verdes; falta autorización para publicar | 2026-08-22 |
| Codex (este hilo, edición masiva Compras) | ✅ EN MAIN | Selección de hasta 100 compras ya creadas; cambia uso tributario, control interno y tags sin pisar campos omitidos; reintento seguro de fallos parciales; PR #57, CI `32594481883`, Coolify y salud pública verdes | 2026-08-22 |
| Codex (este hilo, correctivo edición masiva) | ✅ EN MAIN | Las compras de meses declarados conservan su uso tributario, pero el lote sí guarda control interno y tags; muestra el motivo y el total fiscal protegido; PR #60, CI `32598659878`, Coolify, salud, OpenAPI y paquete web públicos verdes | 2026-08-22 |
| Claude (tarea programada `nomina-loop`) | ✅ COMPLETA | Solo tocó `backend/app/{schemas,services/payroll}/`; servicio de empleados (alta/edición/baja) con 409 por identificación duplicada y baja como transición de estado propia; commit `ab41b9a` (main+release), CI `32581785053` verde. No tocó archivos de otra sesión (CxP/Tributario) que colisionaron en el mismo checkout durante la corrida | 2026-08-22 |
| Claude (tarea programada `nomina-loop`) | ✅ COMPLETA | Servicio de periodos: borrador idempotente (borrar+reinsertar entradas, filtra empleados vigentes por fecha) y aprobación que bloquea regenerar; commits `facc794`/`84317f3`. Al publicar detecté un `git merge origin/main` en vivo del humano (commit `382967e`) y paré sin tocar `main`. El humano integró `release` a `main` después vía PR (merge `6593487`), quedando `facc794` en ambas ramas | 2026-08-22 |
| Claude (tarea programada `nomina-loop`) | ✅ COMPLETA | Endpoints `/payroll/*` (`app/api/payroll.py`) sobre los servicios ya probados, con `execute_idempotent` y scopes propios `payroll:read`/`payroll:write` sumados a `ALL_DEV_SCOPES`; commit `dda63b9` (main+release). CI verde en el run 32590851310 tras reintentar solo el job de despliegue (blip transitorio de Coolify, no del código — verificado con build+run local de la imagen Docker) | 2026-08-22 |
| Claude (tarea programada `nomina-loop`) | ✅ COMPLETA | Tipos `PayrollEmployee`/`PayrollPeriod`/`PayrollEntry` (y sus inputs) en `frontend/src/api.ts`, espejo camelCase de `app/schemas/payroll.py`, sin wrapper propio (patrón `apiRequest<T>` directo, igual que `Payable`); commit `1958de7` (main+release). CI verde en el run 32598659878 (`Frontend` 7m9s, `Deploy production to Coolify` 4m59s) | 2026-08-22 |
| Claude (tarea programada `nomina-loop`) | ✅ COMPLETA | `PayrollPage.tsx` (`frontend/src/components/payroll/`) con pestañas Empleados y Roles, mismo patrón `Erp*` que `PurchasesPage.tsx`; sin ruta ni entrada de menú todavía (siguiente pendiente es el cableado en Sidebar/App/navigation, y después el E2E). Commit `8407daf` (main+release), CI del run `32601781683` verde | 2026-08-22 |
| Claude (tarea programada `nomina-loop`) | ✅ COMPLETA | Sección `payroll` cableada: entrada "Nómina" en el grupo Administración de `Sidebar.tsx`, carga bajo demanda en `App.tsx` (`ErrorBoundary`+`Suspense`) y `tests/navigation.ts` actualizado; probado primero en rojo agregando "Nómina" a `sidebar-collapsible.spec.ts`. Commit `47db0aa` (main+release), CI del run `32604527269` verde. Falta el E2E dedicado `payroll.spec.ts` | 2026-08-22 |
| Claude (tarea programada `nomina-loop`) | 🛑 TAREA APAGADA | `frontend/tests/payroll.spec.ts`: 8 pruebas E2E de Nómina (alta/edición/baja de empleado, borrador→aprobación de periodo, 409 por identificación duplicada y por regenerar periodo aprobado), con backend de nómina mockeado en memoria; verificadas en rojo revirtiendo dos guards reales de `PayrollPage.tsx` antes de confirmar. Commit `2c38097` (main+release), CI `32607215220` verde. Era el último pendiente de `docs/NOMINA_PENDIENTES.md`: apagué la tarea programada `nomina-loop`, no queda trabajo de nómina en cola | 2026-08-22 |

| Claude (tarea programada `observabilidad-loop`) | 🟢 ACTIVA | Fase 1 y 2 de `docs/OBSERVABILIDAD_PENDIENTES.md` completas (pendientes 1-9), **✅ EN MAIN** (PR #62). **Fase 3 AUTORIZADA por el humano el 2026-08-31**; pendiente 10 (`ops.list_failures`, tool MCP de solo lectura sobre `ops_failures.list_failures`) retomado sin conflicto tras liberarse `app/mcp/server.py`/`tool_fingerprints.py`/`contracts/mcp-tools.yaml` (la tool `tax.process_received_reports` de la otra sesión ya estaba en `main`). Commit `2b9c269` en `release`, CI `33395454766` verde. Detalle en la Bitácora de `docs/OBSERVABILIDAD_PENDIENTES.md`. Sigue el pendiente 11 (`ops.retry_failure`) en la próxima corrida. Publica solo en `release` | 2026-08-31 |
| Codex (este hilo, reportes SRI diarios) | ✅ EN PRODUCCIÓN | Flujo local consulta ayer; REST/MCP importa de 1 a 5 TXT ya cargados y encola recuperación XML con tenant, fecha, política, idempotencia y auditoría. PR `#63`, merge `f37743b`, CI `33392739692`, Coolify, salud pública, OpenAPI y MCP protegido verdes. Falta emitir la cuenta local mínima y acordar la hora. Los cambios sin commit de `ops.list_failures` siguen intactos y fuera de esta entrega. | 2026-08-31 |
| Codex (este hilo, refresco SRI mensual) | ✅ EN MAIN Y PROBADA | Ejecuta Chrome visible por SRI en Línea, toma ambos accesos del Llavero, consulta mes de ayer con día Todos y carga los reportes a IAERP. PR `#69`, merge `af64e3d` y CI `33415359865` verdes. Dos corridas reales de agosto devolvieron el mismo conjunto de 3 reportes y 468 filas; la segunda reutilizó las claves de idempotencia por contenido, sin repetir la escritura. Tarea activa a las 08:00. | 2026-08-31 |
| Codex (este hilo, SRI multiempresa) | ✅ EN PRODUCCIÓN | `--all` procesa DATA-CLIP, BTOB SAS y LEXCODE con RUC/clave, cuenta IAERP y perfil de Chrome separados. Evidencia previa: 468 registros en DATA-CLIP y 18 en BTOB. LEXCODE quedó provisionada con cuenta `tax:write`; dos corridas reales listaron las mismas cuatro facturas de agosto y la UI conservó cuatro compras, sin duplicarlas. El preflight RUC↔tenant y la validación local de todos los receptores bloquean cuentas o sesiones cruzadas antes de guardar evidencia. Diez pruebas Node y revisión de seguridad GO. PR `#73`, merge `e194140`, CI `33427391055`, Coolify y salud pública verdes; tarea diaria activa a las 08:00. | 2026-08-31 |
| Codex (este hilo, razón social XML SRI) | ✅ EN PRODUCCIÓN | El SRI rechazó el valor `LEXCODE AUDIT S.A.S.` en `razonSocial`. Factura y nota de crédito transliteran nombres fiscales a un subconjunto ASCII seguro (`LEXCODE AUDIT SAS`) sin cambiar el nombre legal ni el RIDE; comprador cubierto por la misma regla. Revisión fiscal, CI, Coolify y salud pública verdes en PR `#73`, merge `e194140`. Un comprobante de prueba ya `REJECTED` se archiva y sustituye por uno nuevo; no se reenvía su XML firmado anterior. | 2026-08-31 |

> **Orden de migraciones:** resuelto. Campañas se integró después de CxP, así
> que `e5f6a7b8c9d0` pasó a colgar de `e6f7a8b9c0d1` en vez de `da1e2f3a4b5c`.
> Un solo head de Alembic.
| Otra sesión (Sonnet 4.6) | ⚠️ ¿activa? | Venía haciendo Sprints UI/UX (sidebar, forms) y muteando tests | reciente |

> Si eres una IA nueva y esta tabla muestra a alguien 🟢 ACTIVA, **no toques su
> área**. Pregunta al humano antes de continuar.

## 3. Estado REAL del proyecto (no el progress bar de SPRINT_STATUS.md)

El progress bar de `SPRINT_STATUS.md` está DESACTUALIZADO. La verdad por commits:

- **Sprint 1** (CRM Kanban Foundation) ✅
- **Sprint 2** (CRM Kanban Advanced) ✅ — quick-add, modal detalle, bulk,
  filtros, atajos. (En el doc puede aparecer "SKIPPED": está mal, sí se hizo.)
- **Sprint 3** (Sidebar colapsible + UX) ✅
- **Sprint 5** (Forms verticales WCAG) ✅
- "Sprint 6 - Sidebar Mejorado" ✅ (numeración desviada del plan)
- **Sprint 4 (Invoice Spreadsheet UX)** ✅ — grid editable inline
  (`InvoiceSpreadsheet.tsx`) con recálculo en vivo contra `/invoices/preview`,
  validación inline, navegación por teclado y `invoice-spreadsheet.spec.ts`
  (10/10). Ejecutado por Codex, verificado por Claude (build+lint+E2E verdes).
- **Deuda de calidad CERRADA:** los tests a11y borrados/debilitados fueron
  restaurados y arreglados de verdad (commit 89b2e6c). No los vuelvas a mutear.

### Basura de colisión (LIMPIADA)
- Todo `frontend/src/components/form/` ELIMINADO (dir muerto: `NewInvoiceFormVertical`,
  `PartyFormVertical`, `LeadWithPartyFormVertical`, `FormSection/Grid/Progress` —
  0 usos externos). La factura viva es `NewInvoiceForm` en App.tsx con
  `InvoiceSpreadsheet`; los forms accesibles vigentes ya están en App.tsx.
- CSS `.invoice-lines`/`.invoice-line-row`: ELIMINADO.

⚠️ La numeración de sprints entre `SPRINT_STATUS.md` y los commits NO coincide.
Guíate por commits + este doc, no por el progress bar.

## 4. ⚠️ Ramas enredadas (revisar antes de push)

Las dos sesiones mezclaron `main` y `release`:
- `AGENTS.md` dice: `release` = preprod (rama de trabajo), `main` = producción
  (Coolify despliega SRI real desde `main`). Solo `release → PR → main`.
- **Realidad al 2026-07-21:** hay trabajo committeado directo en `main` y las
  ramas divergen. ANTES de pushear: confirma en qué rama estás
  (`git rev-parse --abbrev-ref HEAD`), qué observa Coolify, y NO metas trabajo
  de UI/tests de prueba directo a `main` sin querer disparar un deploy de
  producción. Ante la duda, trabaja en `release` y consulta al humano.

## 5. Flujo de trabajo acordado con el humano

1. `git fetch` → trabajar sobre la última versión del remoto.
2. Cambios pequeños y verificados (lint + build + tests reales).
3. Commit + push apenas verde. Actualizar la tabla de la sección 2.
4. Al cerrar sesión: actualizar `docs/STATUS.md`, `ISSUE_TRACKING.md` y este
   doc con lo hecho y lo pendiente.

## 6. Herramientas compartidas

- **graphify** instalado: grafo de código en `graphify-out/` (gitignoreado).
  Para preguntas de "cómo se conecta / qué afecta X" usa `graphify query|path`
  antes de leer archivos. Se reconstruye solo en cada commit (git hook).
- Fuente de verdad operativa: `docs/STATUS.md`. Tareas 1x1: `ISSUE_TRACKING.md`.
  Reglas del repo: `AGENTS.md`.


## Sesión ATS — 2026-10-27

Codex: EN PRODUCCIÓN. PR #85 (ATS) y #86 (dominio Coolify); CI manual
40371809581 verde. API/web sanas en 5bd095d. Revisiones fiscal y plataforma GO.
Septiembre BTOB: ATS v1 generado con 20, ZIP descargado y XML verificado; no
presentado ni marcado como declarado. Coolify ahora usa coolify.b2b.com.ec,
con DNS/túnel y dominio principal respaldados. No se desplegó por SSH.
Cambios previos de notificaciones y scripts SRI conservados fuera de la entrega.


## ATS automático — 2026-10-27

Codex: EN PRODUCCIÓN por PR #88 y CI/Coolify 40376868467. API/web sanas en
5bc215d. 20 automático para ventas sin dato, sin elegir cada mes. Julio y
agosto generados en la sesión BTOB sin tocar el selector; ZIP/XML descargados y
verificados. XML existentes conservados. No se presentó ni marcó declaración.
29 pruebas ATS y 6 E2E pasan; revisión fiscal/plataforma GO. Cambios locales de
notificaciones y scripts SRI siguen fuera de la entrega.


## ATS identificación — 2026-10-27

Codex: EN PRODUCCIÓN por PR #90, `2f74b6e`. CI/Coolify `40411761365`
verdes; API/web sanas y revisión comprobada. 816 backend/396 E2E pasan,
migración PostgreSQL verde y revisiones fiscal/plataforma GO.
Copia julio v2 con persona natural confirmada pasa XSD. Regeneración desde
sesión pendiente de ingreso del operador; no se presentó ante SRI.
No incluye notificaciones ni scripts.

## ATS advertencias compras — 2026-10-27

Codex: EN PRODUCCIÓN 2026-10-28, PR #92/#93, revisión076150f.
CI completo/Coolify40606289186 verdes, API/web sanas y revisión comprobada.
825 backend/396 navegador pasan; prueba sintética en API confirma umbral
completo, fuente intacta, ventas15% y XSD válido. dnspython2.9.0 auditado.
Avisos del portal comparando12% siguen pendientes; no alterar IVA ni afirmar
aceptación SRI. Generar ZIP nuevo. Notificaciones y scripts fuera.

## 28 de noviembre de 2026 · Expedientes regulatorios

Piloto local con API, explorador y consultas MCP. El [avance y las pruebas](.kiro/specs/expediente-regulatorio/avance-piloto.md) documentan las verificaciones pendientes para publicar.

### Expedientes regulatorios · nombres del explorador

El explorador usa rutas canónicas para la jerarquía regulatoria e identificadores para expedientes y documentos. Guardar los nombres visibles por empresa permite cambiar las etiquetas sin modificar una presentación tributaria ni su evidencia.

### 8 de diciembre de 2026 · Ficha y sustitutivas

La prueba de integración `backend/tests/test_regulatory_reading_mcp_flow.py` recorre la lectura privada, confirmación, sustitución y consulta MCP con un PDF sintético. El resumen mensual y el anual comparten la selección de la versión vigente. Los expedientes antiguos con un período ambiguo requieren verificación antes de vincularlos a un mes.

### Tributario · Aislamiento del receptor

Integrado el control de pertenencia en carga individual, vista previa y confirmación masiva, con diagnóstico de XML recuperados y pruebas sobre históricos. La migración ca82147b0f92 extiende el esquema de diagnósticos del PR 128. No se ejecutan eliminaciones de documentos, anulaciones ni reclasificaciones masivas de fallos históricos.
