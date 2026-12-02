# Conectar Microsoft 365 a IAERP

IAERP admite correo de Exchange Online con autorización delegada. Mantener la
misma dirección al salir de Google Workspace no transfiere su autorización a
Microsoft. El usuario debe conectar el buzón nuevo en **Empresa → Canales e
integraciones → Microsoft 365**.

## Configuración del operador

1. En el [centro de Microsoft Entra](https://entra.microsoft.com/), registrar una
   aplicación web de un solo directorio, por ejemplo **IAERP correo**. Guardar
   el identificador de aplicación y el identificador de directorio.
2. Registrar como redirección **Web** la dirección exacta:
   `https://iaerp.b2b.com.ec/api/v1/crm/integrations/microsoft/callback`.
   En desarrollo se puede usar
   `http://localhost:8000/api/v1/crm/integrations/microsoft/callback`.
   El intercambio del código ocurre en el servidor; no usar el tipo SPA.
3. Agregar permisos **delegados** de Microsoft Graph: `User.Read`,
   `Mail.ReadWrite` y `Mail.Send`. El flujo también pide `offline_access` para
   renovar el acceso sin pedir autorización en cada envío. Si el directorio
   exige aprobación del administrador, completarla allí.
4. Crear un secreto del cliente y copiar su **Value**, que sólo se muestra
   completo al crearlo. **Secret ID** identifica la credencial y no sirve para
   autenticar IAERP. Si el Value ya quedó oculto, crear otro secreto.
   No pegarlo en chats, documentos, capturas o Git.
5. Definir en Coolify, en **Production Environment Variables** (no en Preview),
   y habilitar las tres credenciales sólo para runtime:

   ```dotenv
   MICROSOFT_TENANT_ID=<UUID del directorio Entra>
   MICROSOFT_CLIENT_ID=<identificador de aplicación>
   MICROSOFT_CLIENT_SECRET=<secreto almacenado fuera de Git>
   MICROSOFT_OAUTH_REDIRECT_URI=https://iaerp.b2b.com.ec/api/v1/crm/integrations/microsoft/callback
   ```

6. Publicar por el flujo `release → PR → main → CI → Coolify`, con la
   autorización exigida en [AGENTS.md](../AGENTS.md). Aplicar las migraciones
   `f291b730c2de` y `74b1d8c90ea2` mediante el arranque de despliegue previsto.
   No sustituir el despliegue por SSH o Docker manual.

El directorio Entra configurado no es el `tenant_id` de IAERP. Cada conexión
sigue ligada a la empresa y al usuario autenticados en IAERP. Esta entrega
admite el directorio Entra configurado por el operador; no acepta directorios
arbitrarios enviados por el cliente ni cuentas personales de Outlook.com.

`Mail.ReadWrite` permite reservar un borrador con identificador inmutable antes
de enviarlo. Así IAERP conserva la referencia del mensaje y del hilo para CRM,
contratos y recuperación de envíos inciertos. No se solicitan permisos de
aplicación ni acceso general sin usuario. La documentación oficial describe el
[registro de aplicaciones](https://learn.microsoft.com/en-us/entra/identity-platform/quickstart-register-app),
el [flujo de código con PKCE](https://learn.microsoft.com/en-us/entra/identity-platform/v2-oauth2-auth-code-flow)
y el [envío con identificadores inmutables](https://learn.microsoft.com/en-us/graph/outlook-immutable-id).

## Conectar la cuenta

1. Abrir la empresa correcta en IAERP y entrar en **Empresa → Canales e
   integraciones** con permiso `communications:write`.
2. Elegir **Conectar Microsoft 365**, iniciar sesión con el buzón migrado y
   revisar el consentimiento. IAERP vuelve al panel con la dirección conectada.
   Completar el proceso en el mismo navegador; no reenviar el enlace de
   autorización. La prueba del navegador vence en diez minutos.
3. Confirmar que Microsoft 365 aparece como proveedor activo. La conexión
   desactiva Gmail para ese mismo usuario y empresa; no borra su historial.
4. Revisar que el remitente de facturas coincida con la cuenta conectada. Esta
   entrega usa sólo el buzón principal; no habilita alias, buzones compartidos
   ni `Mail.Send.Shared`.
5. Usar **Revisar respuestas**. Si aparece que quedan más correos, repetir la
   revisión para continuar el siguiente lote. Se conservan el cursor y la
   deduplicación; reconectar el mismo buzón no duplica las actividades.

La cuenta conectada más recientemente por OAuth por un usuario con rol
`owner`, `admin` o `collections` queda elegida para la cobranza programada de
esa empresa. Una conexión de un usuario sólo de facturación conserva el
remitente programado anterior. Renovar tokens o leer mensajes no
cambia ese remitente. Desconectarla deja esa selección pendiente de reconexión;
el programador no toma otra cuenta de Gmail por su cuenta. Los envíos
interactivos usan la cuenta del usuario autenticado en la empresa activa.

## Comprobación tras publicar

Con datos de prueba y un destinatario acordado, comprobar:

- Factura autorizada: vista previa, remitente principal y un correo con el XML
  y el RIDE correctos. Consultar el recibo antes de intentar otro envío.
- Cobranza web, iPhone y programada: permiso, política y destinatario vigentes,
  una sola aceptación del proveedor e historial consistente.
- CRM: envío, respuesta de prueba y una sola actividad al repetir la lectura.
- Contratos nuevos: envío y lectura del PDF de respuesta dentro del hilo.
- Otra empresa y otro usuario: sin acceso a los tokens ni mensajes ajenos.

Estas comprobaciones reales requieren la cuenta configurada y el despliegue;
las pruebas locales con Graph simulado no acreditan entrega real a un buzón.

## Errores y recuperación

- **Conexión no disponible:** revisar la configuración en el servidor. Las
  variables vacías dejan la integración apagada y no impiden iniciar IAERP.
- **Reconectar:** renovar el consentimiento de la misma cuenta. Se conserva la
  identidad estable del buzón para leer contratos y conciliar envíos previos.
- **Envío pendiente:** Microsoft puede haber aceptado el correo aunque IAERP no
  recibiera la respuesta. Repetir la consulta con la misma clave no repite el
  POST. También se bloquea una nueva clave para un contrato o recordatorio con
  un envío sin completar. La recuperación consulta Enviados por Message-ID.
- **Reserva aún no iniciada:** si falla la lectura del PDF antes del envío, se
  puede reintentar. Sólo quien marca de forma atómica el inicio puede enviar.
  Si el proceso murió después de marcarlo, IAERP conserva el pendiente hasta
  obtener evidencia; no supone que el correo no salió.
- **Hilos antiguos de Gmail:** sus identificadores no son identificadores de
  Microsoft, aunque el buzón conserve la dirección. No se consultan contra
  Graph. Usar la carga manual de la respuesta firmada del contrato cuando
  corresponda; no reenviar el contrato sólo para crear otro hilo.
- **Cambio de buzón:** bloquea la conciliación con la cuenta nueva. Reconectar
  el buzón original antes de consultar un envío reservado por esa cuenta.

Los avisos internos de plataforma que usan Brevo conservan su transporte. Este
cambio cubre los correos de clientes de facturación, cobranza, CRM y contratos.
