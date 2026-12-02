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

Pendientes: CI y publicación.
No se borraron carpetas ni se adjuntaron archivos productivos.
