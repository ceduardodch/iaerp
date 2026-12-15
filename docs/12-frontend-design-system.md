# Sistema de interfaz ERP

Este documento define las plantillas y posiciones de acciones obligatorias de
IAERP. Una pantalla nueva debe componerse con los componentes compartidos antes
de introducir variantes locales.

## Listados de operación

Facturas, Cartera, Compras, Tributario y Catálogos comparten la siguiente secuencia.

1. Encabezado con título y contexto. Totales o cantidad a la derecha, acciones secundarias antes de la acción principal.
2. Período, vistas y filtros en la barra de herramientas. Un cambio de filtro vacía las selecciones de lote que ya no correspondan.
3. Resumen de la selección y detalle. Usar acordeones para conjuntos de documentos y tabla compacta para maestros. En móvil conservar los controles táctiles y el nombre completo.
4. Acciones por fila de bajo énfasis. Las anulaciones mantienen el respaldo y la confirmación.

En Cartera se agrupa por cliente y moneda, con mayor saldo de cuotas vencidas primero y el saldo abierto como desempate. La fecha de emisión y el vencimiento se conservan en el detalle. La vista plana sigue disponible. Se tomaron como referencia la antigüedad de saldos de [QuickBooks](https://quickbooks.intuit.com/learn-support/en-us/help-article/accounts-receivable-reports/run-accounts-receivable-aging-report/L4N7PC2hg_US_en_US) y las facturas pendientes por vencimiento de [Odoo](https://www.odoo.com/documentation/saas-19.1/es/applications/finance/accounting/customer_invoices.html).

En Compras, las excepciones de renta se revisan aparte del total. Tributario muestra por separado la base documental y los meses comparables del 104 vigente. La simulación opcional descuenta deducciones confirmadas y retenciones de renta, no aplica una tarifa por RUC. La [referencia del SRI](https://www.sri.gob.ec/impuesto-renta) corresponde al régimen general de sociedades y admite modificaciones. Un escenario de tarifa fija no reemplaza las tablas progresivas ni la conciliación.

## Principios

En iPhone, si falta un campo obligatorio, el formulario indica su nombre y qué hacer. La ayuda se muestra junto al campo o a la acción que depende de él y se actualiza al corregirlo. Al revisar una factura, un error identifica la línea cuando corresponde y recibe el foco de VoiceOver. El botón final se llama **Guardar borrador**. La ficha del comprobante indica el siguiente paso según su estado y el entorno de emisión. La bienvenida de producción ofrece acceso a la empresa y a las cuentas guardadas. [Guía del W3C para identificar errores y explicar cómo corregirlos](https://www.w3.org/WAI/tutorials/forms/notifications/).

En la recuperación iOS (ADR 0025), «Continuar guardado» identifica un primer
envío aún no intentado y lo explica antes de la acción. «Consultar guardado»
queda reservado a lectura tras un intento; un resultado desconocido conserva
el pendiente. Cerrar ese formulario no se describe como borrar la operación.
El formulario conserva Cancelar durante la revisión y el guardado.

### Cliente nativo iOS

El selector de cuentas (ADR 0023) muestra nombre, usuario y empresa; distingue
proveedores cuando hay varios. Nunca identifica una cuenta sólo por nombre.
Elegir cuenta y abrir sus opciones son controles distintos, con objetivos de
44 pt y etiquetas VoiceOver completas. En tamaños de accesibilidad, la fila
pasa a vertical y retira iconos decorativos para dar ancho al texto; no reduce
la fuente. `AnyLayout` conserva identidad y controles al cambiar la disposición.
La etiqueta nativa del botón reúne los textos visibles de la cuenta; se conserva
ese anuncio junto con el hint de desbloqueo. Quitar confirma nombre,
usuario y empresa y ofrece Cancelar; completar el proveedor es un P2 registrado.
Cambiar cuenta conserva accesos; Cerrar sesión quita sólo el activo. La pantalla
Cuenta muestra la identidad activa y explica esa diferencia.

Desde [ADR 0022](adrs/0022-native-ios-client.md), las pantallas SwiftUI usan
equivalentes nativos compartidos en `ios/IAERP/App/ERPComponents.swift`.
React `Erp*` sigue siendo obligatorio en web; no se copia su DOM en iOS.
La autorización de inicio cubre estas equivalencias del primer incremento:

| Patrón ERP | SwiftUI |
| --- | --- |
| Encabezado y volver | `NavigationStack`, `navigationTitle` y navegación del sistema |
| Toolbar y búsqueda | `ERPSearchField` compartido bajo el encabezado; `searchable` sólo en la demo de regresión |
| Panel/listado/ficha | `List`, `Section`, `NavigationLink` y `ERPDetailRow` |
| Estado visible | `ERPStatusBadge`, texto e icono; nunca sólo color |
| Vacío | `ContentUnavailableView`, con motivo y filtro visible |
| Crear/editar | Textos `Nuevo`, `Editar`, `Guardar`, `Cancelar` intactos; fuera de la demo inicial |

No hay cambio de posición de las acciones de formulario en esta parte.
Usar fuentes semánticas, mínimo táctil 44 pt, colores de sistema, VoiceOver,
modo oscuro y tamaños de accesibilidad. Datos de demostración claramente
marcados. No mostrar botones para funciones aún sin conectar.

La demo inicial de regresión mantiene `searchable` bajo el título. En las
pantallas de trabajo, la auditoría nativa identificó contraste en
`UISearchBarTextField` y textos junto al material de la barra. Se usa
`ERPSearchField`: `TextField` SwiftUI con prompt/texto `Color.primary`, icono
oculto a VoiceOver y limpieza con objetivo de 44 pt, dentro de la primera
sección de la lista. Evita otra barra, conserva teclado de búsqueda, Dynamic
Type y los contratos de consulta. Listas/formularios usan borde de scroll
`.hard` para contenido denso; no se excluyen hallazgos de la auditoría.
`ERPListSummary` muestra «Resultados: n» y «Hasta 100 por consulta» en textos
separados con fuente `footnote` y altura intrínseca, junto al buscador.
Los títulos de trabajo usan tamaño inline para dejar espacio al contenido.

`ERPStatusBadge` usa `HStack` y texto con altura intrínseca, sin limitar Dynamic
Type; el estado corto `Demo` anuncia «Modo de demostración». Avisos, encabezados
y ficha usan `Color.primary` explícito. El aviso de datos de prueba ocupa un
footer corto. La ficha distingue estado del documento/SRI y estado de cobro.
En Nueva factura, la barra inferior mantiene «Cancelar» y una acción principal.
«Revisar importes» consulta los totales y los muestra. Después, un segundo toque
en «Guardar» crea el borrador. Si se edita una línea, la acción vuelve a «Revisar
importes». En tamaños de accesibilidad las dos acciones se apilan. Un rechazo
permite corregir el borrador. Una respuesta incierta conserva la operación.
`ERPPrimaryActionStyle` conserva texto legible al deshabilitar Guardar; usa
colores semánticos de fondo/texto en ambos modos. Los campos de líneas tienen
foco por UUID y el teclado comparte una acción «Listo». El formulario y su
barra de acciones son vistas hermanas, sin superponer controles al contenido.
Formulario y fichas ocultan el efecto de borde y usan fondo opaco en la barra
de navegación para que el material no desvanezca datos fiscales. Las fichas
de cliente/factura ocultan las pestañas; Volver recupera la navegación principal.

Cuenta abre los datos de empresa en una hoja propia para evitar que RUC y
permisos queden bajo la barra de pestañas con texto máximo. Empresa y visor
comparten `ERPCloseButton`: icono del sistema, objetivo de 44 pt y etiqueta
VoiceOver «Cerrar».

El escudo de ventana opaco cubre el selector de apps, incluidas hojas y visor,
al recibir `willResignActive`; se retira al volver a primer plano. No se marca
el contenedor completo con `privacySensitive`: esa marca redactaba también
el acceso y otros controles en iOS 26.5. No se muestran datos sintéticos como
sustituto de una consulta real fallida.

- Consistencia operativa antes que decoracion.
- Una accion primaria visible por pantalla.
- El usuario siempre sabe si esta consultando, creando o editando.
- Acciones frecuentes no dependen de menus ocultos.
- Los estados `loading`, vacio, error, sin permisos y guardado son parte de la
  plantilla, no decisiones de cada modulo.
- Desktop y movil mantienen la misma jerarquia y nombres.

## Plantillas

### Dashboard

- `ErpPageHeader` con periodo/contexto y acciones globales.
- KPIs en `ErpMetricGrid`.
- Secciones de seguimiento ordenadas por urgencia.
- No incluye formularios de alta dentro del dashboard.

### Listado

- `ErpPageHeader`: titulo a la izquierda y `Nuevo <entidad>` arriba a la derecha.
- `ErpToolbar`: busqueda, filtros, vista y exportacion debajo del encabezado.
- `ErpPanel`: tabla o tarjetas con conteo visible.
- La ultima columna se llama `Acciones`.
- `Editar` es accion directa; acciones secundarias van en menu contextual.
- Excepcion Compras (2026-11-17): `Anular` va visible bajo el numero de la
  compra en su fila, para no depender de `Pagar` ni del desplazamiento horizontal.
  Abre el modal de confirmacion existente; nunca aplica el cambio al pulsarlo.
- La seleccion masiva, cuando exista, reemplaza temporalmente la toolbar.

### Tributario y Expedientes

Tributario abre «Resumen anual» y conserva «Declaración mensual» y «Retenciones»
como pestañas `ErpTabs`. Los accesos explícitos desde el tablero mantienen su
destino. El año inicia con el calendario de `America/Guayaquil`; cambiarlo
renueva las consultas de la empresa activa sin conservar respuestas de otro año.
El resumen presentado del 104 precede al escenario documental de IAERP, que
queda en un desplegable. Herramientas secundarias del mes también se pliegan.

La matriz enero-diciembre usa `ErpDataTable`. Su prop opcional `footerCells`
crea un `tfoot` y conserva las etiquetas de columna en móvil. La última columna
expone ventas menos compras; las retenciones se muestran aparte. Cada cifra
identifica su fuente, diferencia y cobertura; ausencia de dato y cero son
estados distintos. Un enlace lleva al expediente de cada presentación.

Expedientes usa `ErpModal` para confirmar el borrado de una carpeta o expediente
vacío, con nombre, ruta, cantidad afectada y foco inicial en «Cancelar». El
servidor rechaza el conjunto si tiene documentos o presentaciones. Las raíces
de organismos no ofrecen borrado. La carga de varios PDF muestra estado por
archivo, conserva éxitos y permite reintentar sólo los pendientes, con su misma
clave de idempotencia.

### Listados anuales de Facturas y Compras

- Al entrar, el selector usa el año actual de `America/Guayaquil`. Permite
  consultar otro año sin depender de las fechas de los documentos cargados.
- El importe del año se muestra en `meta` de `ErpPageHeader`, arriba a la
  derecha. Las acciones de crear conservan su posición estándar.
- El resumen y los meses proceden del servidor sobre todos los documentos
  que coinciden con el año y los filtros; no se suman sólo las filas cargadas.
  Las monedas se muestran por separado y un error nunca se presenta como cero.
- Los meses se ordenan del más reciente al más antiguo en acordeones nativos
  `details`/`summary`. El primer mes abre al entrar; los demás se pueden abrir
  por teclado. Cada mes conserva encabezados de tabla, acciones y paginación.
- Facturas llama al importe **Total de documentos**: mantiene el contenido del
  listado, incluidas las notas de crédito con su importe documental positivo
  y los estados no archivados. No representa ventas netas ni una liquidación
  fiscal. Compras llama al importe **Total vigente** y excluye las anuladas,
  aunque esas filas puedan consultarse con su filtro de estado.
- Cambiar de año o filtros descarta selecciones y páginas anteriores. La
  conciliación bancaria conserva sus candidatos de otros años; la etiqueta
  anual identifica compras registradas, no el saldo del banco.

### Ficha

- Breadcrumb/contexto sobre el titulo.
- Estado y metadatos junto al titulo.
- `Editar` arriba a la derecha.
- Informacion agrupada en secciones estables, no como un formulario deshabilitado.
- Actividad, auditoria y documentos relacionados aparecen despues de los datos
  principales.

### Crear y editar

- El mismo `ErpFormPanel` sirve para alta y edicion.
- Titulo explicito: `Nuevo contacto` o `Editar contacto`.
- Campos agrupados por significado y ordenados segun el flujo del negocio.
- Barra de acciones al final: `Cancelar` primero y `Guardar` despues.
- En movil la barra queda visible al final del viewport.
- Errores de campo aparecen junto al campo; errores generales usan `role=alert`.
- El boton guardar muestra estado pendiente y evita doble envio.

### Configuracion

- Navegacion secundaria a la izquierda en desktop y tabs en movil.
- Cada seccion guarda de forma independiente.
- Acciones destructivas viven en una zona separada y nunca junto a `Guardar`.

## Acciones estandar

| Accion | Posicion | Variante | Texto |
| --- | --- | --- | --- |
| Crear | Encabezado, derecha | Primary | `Nuevo <entidad>` |
| Editar ficha | Encabezado, derecha | Secondary | `Editar` |
| Editar fila | Ultima columna | Ghost | `Editar` |
| Guardar | Final del formulario, derecha | Primary | `Guardar` |
| Cancelar | Inmediatamente antes de guardar | Secondary | `Cancelar` |
| Eliminar/revocar | Zona de peligro o menu | Danger | Verbo explicito |
| Volver | Breadcrumb o enlace superior | Ghost | `Volver a <lista>` |

No se usaran sinonimos para la misma accion (`Crear`, `Agregar`, `Añadir`) dentro
de la interfaz. IAERP usa `Nuevo`, `Editar`, `Guardar`, `Cancelar` y
`Eliminar/Revocar`.

## Componentes base

- `ErpButton`
- `ErpPageHeader`
- `ErpToolbar`
- `ErpPanel`
- `ErpFormPanel`
- `ErpStatusBadge`
- `ErpEmptyState`
- `ErpActionCell`

Los componentes viven en `frontend/src/components/erp/`. Los modulos pueden
componerlos, pero no duplicar estructura, espaciado, variantes de botones o
posiciones de acciones.

## Accesibilidad

- Todos los botones conservan nombre accesible y foco visible.
- Iconos sin texto requieren `aria-label`; iconos decorativos son
  `aria-hidden`.
- Formularios anuncian errores y estados pendientes.
- Tablas mantienen encabezados reales y acciones por fila identificables.
- La barra fija movil no cubre campos ni mensajes.
- `prefers-reduced-motion` elimina movimientos no esenciales.

## Navegacion principal

- Los modulos conservan estos grupos: `Resumen`; `Comercial` (`CRM`,
  `Contactos`, `Contratos`); `Operaciones` (`Facturas`, `Cartera`, `Compras`,
  `Tributario`); y `Administracion` (`Catalogos`, `Empresa`, `Nómina`, `Avisos`,
  `Errores`). El historial de errores usa la plantilla Listado con filtros de
  fecha/origen y descarga JSON en `ErpToolbar`; no tiene alta manual.
- En escritorio, la barra lateral plegable ofrece Resumen y grupos desplegables.
  La cabecera identifica la empresa y permite buscar módulos y contactos con
  Ctrl+K o Cmd+K. Los resultados se limitan a contactos del contexto activo.
- En móvil, la cabecera muestra sección, empresa, RUC, búsqueda y menú.
  El boton abre un panel lateral con todos los grupos; no se usa una fila
  horizontal de modulos.
- El panel movil se cierra con `Escape`, clic exterior, el boton de cierre o al
  elegir un modulo. Atrapa el foco mientras esta abierto y lo devuelve al boton
  `Menu` al cerrar.
- Todos los destinos y controles moviles miden al menos 44 por 44 pixeles. La
  lista permite desplazamiento vertical sin crear scroll horizontal en la
  pagina.
- Al elegir un modulo, el foco pasa a `#main-content` para evitar que usuarios
  de teclado recorran otra vez toda la cabecera.

## Cobro rápido y retenciones

- Al entrar a Cartera, un usuario con permiso de escritura cruza los XML de
  retención ya importados; las consultas GET no cambian saldos.
- `Registrar cobro` prepara el saldo en el servidor antes de abrir el formulario.
  Precarga el neto pendiente y la fecha de Guayaquil. No asigna un método de pago
  ni calcula retenciones desde porcentajes esperados del cliente.
- El usuario elige el método y confirma con `Guardar`. Puede cambiar el monto
  para un abono parcial. XML adicionales, retenciones y descuentos viven en una
  sección desplegable; lo ya aplicado no se vuelve a ingresar.
- Un error de preparación no abre el formulario ni registra dinero. Los
  reintentos conservan la clave de idempotencia; cambiar el cobro usa otra clave.
- Si una retención requiere revisión, el aviso lo explica sin presentar códigos
  internos ni asumir que se descontó del saldo.

## Revision

Una pantalla no cumple Definition of Done si:

- crea una variante local de boton ya existente;
- mueve acciones estandar sin una decision documentada;
- no contempla estados vacio/error/permisos;
- solo funciona con mouse o en desktop;
- introduce una sexta plantilla sin actualizar este documento.

### Catálogos dentro de la factura móvil

En los selectores de cliente y producto, el botón **Nuevo** abre un formulario con la empresa visible. Primero se consulta la identificación o el código exacto. Cuando hay coincidencia, **Usar este cliente** o **Usar este producto** vuelve a la factura. **Guardar** requiere confirmación del servidor antes de añadir el registro al borrador. **Cancelar** conserva las líneas existentes. El alta de productos muestra el precio unitario sin IVA y exige elegir una tarifa vigente. La ficha de la factura distingue **Emitir en pruebas**, **Revisar correo** y **Correo capturado**. La confirmación muestra la empresa, el total y el destino.

En la ficha móvil de producción, **Revisar emisión** muestra empresa, cliente, número y total. **Emitir factura al SRI** confirma la transmisión. Una vez autorizada, **Preparar correo** muestra el destinatario y cada archivo por nombre. **Enviar correo al cliente** confirma ese envío. Un resultado incierto ofrece **Consultar estado**. La aceptación del correo por el proveedor conserva su referencia.
