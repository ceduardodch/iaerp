# Tributario anual y Expedientes — 2 de diciembre de 2026

## Alcance acordado

Carlos pidió ordenar Tributario, mostrar enero a diciembre del año actual con
selector de otro año y total por fila y columna. Confirmó que la fuente debe
ser el Formulario 104 presentado, con diferencias contra IAERP, y que el
resultado es ventas menos compras, con retenciones aparte. También pidió
borrar carpetas y adjuntar varios archivos en Expedientes. Continúa vigente su
autorización de push, PR, merge y publicación por Coolify.

## Criterios fiscales

- Presentación confirmada vigente como fuente; sustitución íntegra, con
  trazabilidad hasta casillero, página y declaración.
- Doce meses fijos, año fiscal de Guayaquil por defecto y selector explícito.
- Bases netas del 104, 419 y 441 identificados, retenciones 609 y 731 separadas.
- Ausente distinto de cero; total completo sólo con doce meses conocidos y
  subtotal parcial con cobertura cuando faltan cifras.
- Diferencias sólo entre fuentes conocidas y comparables; datos preliminares
  de IAERP sin cifra de comparación, sin modificar el motor de liquidación.
- Permisos y aislamiento de empresa; lectura sin escrituras de negocio.

## Criterios de Expedientes

- Confirmación del alcance antes de borrar contenedores vacíos; documentos y
  presentaciones bloquean toda la operación, raíces de organismos protegidas.
- Conservación de períodos fiscales, evidencia y objetos almacenados.
- Idempotencia y auditoría atómicas, rutas por segmentos, bloqueo compartido
  frente a adjuntos concurrentes y controles de empresa y permiso.
- Varios PDF en una selección, progreso y resultado por archivo; un fallo
  parcial conserva los éxitos y reintenta sólo los pendientes.

## Evidencia local

Datos sintéticos exclusivamente, PostgreSQL 17 y Redis locales aislados.
El intérprete de prueba usa `PYTHONPATH=.` y se comprobó que importa el código
de la copia aislada, sin tomar la instalación editable de la copia principal.

- Expedientes: siete pruebas nuevas correctas, incluidos borrado/adjunto
  concurrentes, idempotencia, tenant ajeno, carpeta con documentos, presentación,
  rutas con prefijos parecidos y nombres municipales de longitud máxima.
- Regresión de expediente y cuatro pruebas de saldos con fecha fija: 23
  correctas. Las cuatro pruebas fijan el día fiscal al vencimiento de su factura
  sintética; conservan todas sus aserciones y evitan depender del calendario.
- Tipos y lint del servicio de borrado, esquemas y API correctos.

- Candidato conjunto: **1.223 pruebas backend correctas**, 30 omisiones previas,
  en 324,24 s. Catorce pruebas nuevas de Tributario anual y cuatro regresiones
  del expediente tributario incluidas; revisión fiscal/plataforma sin P0/P1.
- Lint y mypy de las 184 fuentes del servidor correctos; los dos contratos YAML
  y sus referencias válidos. Consultas anuales contra API local real correctas.
- Capturas sintéticas de la matriz anual revisadas en escritorio y móvil. Móvil
  conserva una matriz compacta con desplazamiento propio y columna del mes fija.
- Auditoría independiente de cambios en pruebas previas: se conservan las
  aserciones de importes, confirmaciones, persistencia y accesibilidad al adaptar
  la navegación a pestañas y herramientas plegables.

- Regresión completa conjunta: **512 recorridos de interfaz correctos**, cuatro
  omitidos OIDC que CI ejecuta aparte, en 5 minutos. Build/lint correctos con
  tres avisos previos. Repetición independiente de las 18 pruebas nuevas de
  Tributario/Expedientes correcta; revisión final sin P0/P1.

CI y publicación completados; ver cierre de esta validación.
No se borraron carpetas ni se adjuntaron archivos productivos.

## Promoción y concurrencia de CI

PR #122 integrado en `main` como `cf84199`; su código de aplicación coincide
con el candidato local. El CI de `release` 46934945330 terminó correctamente:
512 recorridos de interfaz en Linux, cuatro omitidos OIDC, 8,8 minutos, y
seguridad correcta. Servidor, OIDC, contratos, migraciones y configuración ya
habían pasado en el candidato de las mismas fuentes de aplicación.

Una ejecución atrasada de `pull_request` (46935842397, revisión `fb00d7d`)
arrancó tras el merge con checkout de `main` y compartió el grupo de
concurrencia con la publicación 46935614701, que quedó cancelada antes de
Coolify. Se detuvo la ejecución vieja; el reintento quedó en cola sin jobs. La corrección de
CI separa grupos `pr` y `ref` con el nombre del evento, incluso si falta el
payload del PR. Push y ejecución manual de una misma rama conservan su grupo;
permisos y compuertas de despliegue no cambian. Revisiones independientes de
plataforma y QA. Se usa el [comportamiento documentado de los PR fusionados](https://docs.github.com/en/actions/reference/workflows-and-actions/events-that-trigger-workflows#pull_request).

La aplicación se publicó por el flujo oficial corregido; ver cierre.

### Incidente externo de GitHub

La corrección se integró por PR #123 como `40ecf9d`; las fuentes de aplicación
siguen idénticas a las validadas. La primera corrida completa de publicación fue
[46940064419](https://github.com/ceduardodch/iaerp/actions/runs/46940064419).
Servidor, interfaz, seguridad, migraciones, contratos y configuración terminaron
correctamente. En esa primera corrida, el job OIDC no arrancó por un HTTP 503 de `ghcr.io` al descargar
la imagen fijada de uv; su reintento quedó en cola y después se canceló, como
se detalla en el cierre.

En ese corte, el [incidente oficial de GitHub](https://stspg.io/1vhl5mtky7g3)
confirmó el incidente `121bhnw0ptrb`, con Actions en avería grave y retrasos en
webhooks y PR. La actualización de las 18:23 UTC informa una mitigación y
recuperación gradual, con trabajo acumulado pendiente. No se omiten las
compuertas ni se despliega por otra vía. La comprobación pública durante la
espera devuelve HTTP 200 en salud y web, con la versión anterior; las rutas
nuevas aún no aparecen en el esquema productivo.

## Cierre de publicación

- PR #122 integrado; PR #123 aísla siempre las corridas de PR, incluso con
  payload ausente. Fuentes de aplicación publicadas: `40ecf9d`, idénticas a las
  validadas localmente y en la regresión completa de Linux.
- El reintento parcial quedó detenido en el procesamiento de GitHub. Se lanzó
  una corrida completa nueva, [46943814359](https://github.com/ceduardodch/iaerp/actions/runs/46943814359).
  En su intento 1, los nueve jobs constan `success`, incluidos OIDC y el
  despliegue en Coolify.
  El estado global quedó `cancelled` cuando GitHub reactivó tarde el reintento
  46940064419; el despliegue ya había terminado. Se canceló ese duplicado con
  OIDC aún en pruebas y sin haber disparado otra publicación; OIDC y CD
  quedaron cancelados en el intento 2 de 46940064419.
- Comprobación pública: salud y arranque 200, esquema 200 y las cuatro rutas
  nuevas presentes; consultas y borrado sin identidad devuelven 401. El sondeo
  de borrado no incluyó cuerpo ni clave, por lo que no podía borrar datos.
- Web 200 con `index-DJeKNRsF.js`; se inspeccionaron once recursos publicados.
  Los módulos de listados, `purchases-R98KWOGe.js`, `tax-Z30_wg3H.js` y
  `RegulatoryPage-CiQEFx45.js` contienen los cambios esperados.
- Verificación del host sólo de lectura: API, web, worker, scheduler,
  importador, Keycloak, PostgreSQL, Redis y MinIO saludables; configuración de
  Keycloak terminada con código 0. El 502 temporal del arranque quedó resuelto.
  Coolify fue el único ejecutor de publicación, sin arranque manual de Docker.
- PostgreSQL, Redis y API de pruebas locales detenidos. Evidencia y capturas
  sintéticas conservadas; no se borraron carpetas productivas ni se usaron
  documentos de clientes en las pruebas.
