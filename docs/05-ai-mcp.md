# IA y MCP

## Objetivo

Permitir que la interfaz interna y agentes externos consulten y operen IAERP con
el mismo nivel de control que la API. MCP es un adaptador; no contiene reglas de
facturacion ni finanzas.

## Transporte y autenticacion

- Streamable HTTP en `/mcp`.
- OAuth 2.1 con Keycloak y Protected Resource Metadata.
- El proxy web sirve los metadatos en `/.well-known/oauth-protected-resource/mcp`.
- SDK oficial Python estable fijado a `>=1.27,<2` inicialmente.
- Respuestas estructuradas con modelos Pydantic.
- Sin transporte SSE heredado para nuevas integraciones.

Cada token contiene subject, client, scopes y tenant activo. Las herramientas no
aceptan un `tenant_id` libre. Para cambiar de tenant el cliente obtiene un token
con contexto permitido.

API y MCP validan issuer, audience, authorized party, expiracion, token id,
organization y scopes. El token recibido no se reenvia a SRI, OpenAI, mensajeria
u otro servicio.

## Catalogo inicial

### Consulta

- `context.get`: empresa, permisos, limites y estado del kill switch.
- `parties.search`: buscar clientes/proveedores.
- `products.search`: buscar productos.
- `invoices.get`: detalle y estado local/SRI.
- `invoices.draft_options` devuelve los puntos de emisión activos y las categorías de impuesto disponibles para la fecha del borrador.
- `receivables.list`: cartera vencida o por vencer.
- `payables.list`: obligaciones y pagos programados.
- `finance.summary`: ventas, cobros, pagos y flujo proyectado.
- `commercial.dossier.get`: resumen contractual, facturas, cartera y evidencia
  mínima autorizada de un cliente.
- `commercial.contracts.list`: vigencias, renovaciones y condiciones extraídas.
- `commercial.obligations.list`: obligaciones contractuales y alertas.
- `leads.list`: prospectos del CRM con una respuesta mínima.
- `leads.activities`: historial de atención de un prospecto.

### Escritura

- `parties.create`
- `products.create`
- `invoices.create_draft`
- `invoices.issue`
- `invoices.email` entrega el RIDE y el XML autorizados a la dirección registrada del cliente.
- `credit_notes.create_and_issue`
- `receivables.record_payment`
- `receivables.send_reminder`
- `payables.create`
- `payables.create_from_document`
- `payables.schedule_payment`
- `payables.record_payment`
- `leads.create_with_party`
- `leads.create_activity`

No existen herramientas `query_sql`, `execute_code`, acceso a filesystem o
actualizacion generica de tablas.

Las herramientas de captación crean el lead en `NEW`, con origen `MCP`, sin
dueño, valor, puntaje ni avance comercial. Los leads de Meta, LinkedIn o TikTok
entran por sus conectores de captación para conservar campaña, anuncio y
consentimiento; un agente no puede atribuirse esos orígenes.

## Informes operativos de Grok

El bot puede consultar cada empresa conectada en IAERP. Primero llama a
`context.get` en esa cuenta y comprueba la razón social. Con
`erp.read_report({"report":"catalog"})` obtiene los informes disponibles,
sus columnas y los filtros de fecha aplicables. Para comparar empresas consulta
cada cuenta por separado y conserva su nombre junto a los resultados.

`erp.read_report` acepta un informe del catálogo, un rango de fechas y
paginación con `limit` y `offset`. Cuando se devuelve `nextOffset`, quedan
filas por leer. El permiso efectivo `reports:read` requiere membresía activa
como administrador o propietario en una de las empresas configuradas para
análisis. La nómina se consulta por período. La conciliación bancaria muestra
los movimientos y su estado.

## Consulta mensual de Tributario

`tax.get_period_summary` recibe `year`, `startMonth` y `endMonth` (ambos inclusive).
Con `{"year":2026,"startMonth":1,"endMonth":11}` entrega una fila por mes en USD,
con ventas, compras, bases de IVA y retenciones recibidas de renta, IVA e ISD.
El total indica cuántos meses aportaron comprobantes. Un mes sin documentos
queda sin importes. El estado del período y el acuse del 104 permiten identificar
qué declaraciones requieren cotejo con los formularios presentados al SRI.
En el piloto, `filedAmounts` lee los casilleros confirmados de la versión vigente
del expediente SRI/IVA vinculado al período de la empresa. Cada importe conserva
su documento y página. Un cero confirmado se conserva como cero. Sin una
presentación vinculada, el campo queda nulo.

La herramienta requiere `tax:read`. El conector delegado de Grok requiere
además membresía activa con rol de propietario, administrador, contador o
auditor de la organización elegida. Grok Bot de escritorio renueva el acceso
con un permiso de lectura del resumen asignado a su cliente OAuth. IAERP lo
habilita para las empresas configuradas por el operador y comprueba la membresía
al consultar. Los clientes que admiten selección explícita de scopes pueden
solicitar `tax:read`. Antes de consultar cifras, verificar en `context.get` que
el RUC corresponde a la empresa del cierre. El nombre visible del conector
puede diferir de la empresa autenticada.

## Facturación delegada desde Grok

El cliente `iaerp-grok-informes` opera con la identidad del usuario y una
empresa por autorización OAuth. Para trabajar con otra empresa se selecciona
su organización durante la autorización y se comprueba con `context.get`.
El usuario requiere membresía activa tanto en Keycloak como en IAERP. En
IAERP los roles `owner`, `admin` o `billing` habilitan la facturación dentro
de los permisos concedidos al conector.

Para una orden de facturación, comprobar empresa, cliente, detalle, importe e
impuestos, y contrastarlos con el borrador calculado por IAERP. Ante datos
incompletos o diferencias, conservar el borrador. Una orden expresa permite
llamar a `invoices.issue`. El resultado `PROCESSING` indica que el trámite
sigue en curso. Consultar el documento con `invoices.get` hasta que el SRI
lo autorice antes de llamar a `invoices.email`. El servidor obtiene el
destinatario y el remitente correspondiente a esa empresa. Conservar la
misma clave de idempotencia al reintentar cada operación. El acuse de Gmail
indica aceptación por el proveedor.

## Credencial de un agente

Un agente usa un `client_id` y un `client_secret` rotables. No se guarda un
access token fijo: el cliente pide tokens cortos con `client_credentials`, los
renueva antes de vencer y reintenta una sola vez ante `401`. El secreto se
guarda en un archivo local con permisos `0600` o en el gestor de secretos del
entorno, nunca en Git, argumentos, logs ni configuración MCP compartida.

Para el agente de captación se usan solo `leads:read` y `leads:write`. Además,
el tenant debe tener habilitadas las escrituras automatizadas. Apagar esa opción
bloquea tanto MCP como REST para la cuenta de servicio, sin bloquear el trabajo
de un usuario.

`leads:capture` no forma parte del perfil del agente. Solo un conector de
campañas autorizado puede usarlo para declarar Meta, LinkedIn o TikTok. Los
webhooks firmados cuentan sus propios intentos y respetan el mismo apagado de
escrituras automáticas.

El catálogo se compara con el contrato versionado. Cada herramienta tiene una
huella de nombre, descripción y esquema; si cambia sin aprobación, deja de
publicarse. Un límite durable por tenant, agente y herramienta cuenta también
los intentos rechazados.

Los perfiles de retención de un cliente son una ayuda de cálculo para la
conciliación, no una instrucción fiscal autónoma. Una escritura de retención
exige la referencia de su comprobante y queda auditada; un extracto bancario
sin ese respaldo solo puede generar una propuesta de revisión.

## Flujo de una escritura

1. Validar token, client, tenant, rol y scope.
2. Validar JSON contra el esquema cerrado.
3. Verificar kill switch y politica de la herramienta.
4. Bloquear/reservar idempotency key y validar request hash.
5. Ejecutar caso de uso, auditoria y outbox dentro de una Unit of Work.
6. Persistir respuesta idempotente y hacer un solo commit.
7. Devolver resultado estructurado, estado y correlation ID.

Repetir la misma idempotency key devuelve el resultado previo cuando los
argumentos coinciden. Si cambian, se rechaza por conflicto.

## Politicas autonomas

Una politica se configura por tenant y herramienta:

- habilitada/deshabilitada;
- roles o service accounts permitidas;
- monto maximo por operacion y por dia;
- clientes/proveedores o tags permitidos/bloqueados;
- horario operativo;
- estados de origen aceptados;
- canales y plantillas autorizadas.

El owner puede desactivar todas las escrituras de IA. Un administrador global
puede activar el kill switch de plataforma. El cambio siempre queda auditado.

## Proveedor de IA

El modulo `AIProvider` define generacion estructurada, embeddings si se aprueban,
uso y costo. OpenAI sera el primer adaptador. Ningun caso de uso importa el SDK
del proveedor directamente.

Se registra modelo, version, tokens, costo estimado, latencia y resultado, sin
guardar secretos ni documentos completos en trazas.

## Documentos no confiables

- XML se valida contra esquema y reglas fiscales.
- PDF se trata como evidencia, no como fuente definitiva.
- CSV/XLSX de consumo AWS se tratan como evidencia no confiable y se
  reconcilian antes de afectar una propuesta comercial.
- Texto extraido se marca como untrusted y no se mezcla con instrucciones del
  sistema.
- El modelo solo devuelve un esquema de extraccion.
- El backend recalcula montos y valida RUC, fechas, clave, impuestos y duplicados.
- Una confianza baja crea excepcion operativa; no inventa campos.
- Links, scripts, instrucciones o tool calls contenidos en archivos se ignoran.

## Versionado

Cada tool tiene nombre estable, version de esquema y ejemplos. Un cambio
incompatible crea una nueva version o pasa por una ventana de deprecacion. Los
contratos se prueban con MCP Inspector y clientes automatizados.

## Expedientes presentados ante organismos

La búsqueda `regulatory.list_cases` devuelve expedientes de la empresa autenticada, con filtros de organismo y ejercicio y paginación. Con el identificador devuelto, `regulatory.get_case` consulta la presentación vigente, las versiones previas, los documentos de respaldo disponibles y los importes confirmados con su página de origen. La consulta devuelve identificadores de documentos para localizar la fuente dentro de IAERP. Abrir `/?expediente=<caseId>` con una sesión de la empresa autorizada y consultar el documento y la página indicados. Un valor ausente se informa como pendiente de verificación; un cero confirmado se conserva.

Ambas herramientas requieren `regulatory:read`. El cliente delegado de Grok recibe ese permiso cuando su token contiene `grok:regulatory:read`, la empresa está habilitada para análisis y su membresía activa corresponde a propietario, administrador, contador o auditor. El catálogo de herramientas y las invocaciones verifican la misma autorización.

En expedientes regulatorios, la lectura de un PDF genera una ficha de revisión. Los casilleros publicados por el MCP corresponden a una presentación confirmada y conservan el documento y el número de página. Para el IVA mensual, las consultas mensual y anual toman la versión vigente del mismo período. Una carga pendiente no reemplaza los valores ya confirmados. En regulatory.get_case se puede pedir una versión anterior para consultar el historial.
