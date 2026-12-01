# ADR 0031 — Correo de Microsoft 365

- Estado: Accepted para desarrollo y validación; publicación sujeta a revisión,
  CI y autorización humana.
- Fecha: 2026-12-01, America/Guayaquil.
- Alcance aprobado: conectar el buzón migrado a Microsoft 365 y conservar los
  correos de facturas, cobranza y CRM.

## Decisión

Mantener Gmail y añadir Microsoft Graph detrás de una selección común de correo
para REST, MCP y workers. El tenant y el usuario proceden de la identidad local;
no se reciben como identidad confiable desde Microsoft ni desde el cliente.

Microsoft usa autorización delegada de código con PKCE y estado de un uso en
Redis. Un nonce por flujo, en una cookie HttpOnly, liga el callback al navegador
que inició la conexión; Redis guarda sólo su hash. Un enlace reenviado a otro
navegador no permite conectar el buzón del destinatario al usuario iniciador.
El callback vuelve a comprobar usuario, empresa, membresía y permisos.
Los tokens se cifran con el mecanismo de secretos existente. El directorio
Entra se fija en configuración del servidor. No se agrega inicio de sesión de
IAERP con Microsoft ni se cambia Keycloak.

Se solicitan `offline_access User.Read Mail.ReadWrite Mail.Send`. Crear un
borrador MIME con `Prefer: IdType="ImmutableId"` y enviarlo conserva un ID de
mensaje y un hilo; `sendMail` por sí solo devuelve una aceptación sin esos IDs.
La aceptación del proveedor no demuestra recepción, lectura ni entrega final.

Al conectar un proveedor se desactiva el otro para el mismo usuario y empresa.
Una selección persistida fija proveedor y propietario para el programador de
cobranza. Sólo una membresía activa con rol `owner`, `admin` o `collections`
puede reemplazar esa selección; el worker vuelve a comprobarla antes de usarla.
Desconectar o renovar tokens no activa otro proveedor. Un error de
Microsoft nunca causa un envío por Gmail.

## Consistencia y recuperación

- Conservar las reservas durables existentes de factura y cobranza móvil.
- Reservar también los envíos Microsoft de CRM, contratos y cobranza web o
  programada antes de la transacción que los consume. Guardar hashes y
  referencias, nunca cuerpo, adjuntos ni secretos en la reserva.
- Elegir al único emisor mediante un bloqueo de fila y marcar el intento antes
  del POST. El recibo del proveedor sobrevive a un rollback del negocio.
- Marcar `business_completed` en la misma transacción del negocio. Hasta ese
  commit, otra clave o usuario no puede repetir el envío de un contrato o una
  cobranza pendiente. Un reintento reconstruye el negocio desde el recibo.
- Conciliar mensajes inciertos mediante consultas a Enviados. No retransmitir
  porque una consulta aún no encuentre el mensaje.
- Separar identidad estable del buzón de la autorización actual. La primera
  permite recuperar mensajes tras reconectar la misma cuenta; la segunda
  invalida una confirmación de primer envío preparada con otra autorización.
- Prefijar los IDs Microsoft con proveedor e identidad estable del buzón.
  Ampliar las columnas de referencias a 512 caracteres. Los campos históricos
  `gmail_*` del contrato mantienen su nombre para no romper clientes existentes.
- No reinterpretar los IDs de Gmail como IDs de Graph. Mantener la carga manual
  del PDF firmado para contratos históricos.

Las escrituras locales conservan política, permisos, idempotencia y auditoría.
Los callbacks bloquean Tenant antes de filas hijas. El envío de factura libera
su reserva antes de llamar al proveedor y bloquea sólo la cuenta de correo,
comprobando la autorización fijada en la vista previa. Libera esa cuenta antes
de finalizar el negocio con Tenant para evitar invertir el orden de bloqueos.
Una respuesta lenta de Graph no retiene el bloqueo de Tenant.

## Límites

El primer conector admite Exchange Online del directorio configurado y el
remitente principal. No agrega buzones compartidos, alias, permisos de aplicación
ni consentimiento a directorios externos. La lectura tiene límites de bytes,
páginas y mensajes; el CRM conserva un cursor para continuar lotes sin perder
mensajes. Un enlace de paginación no puede sacar el token del origen Graph.

Las pruebas usan datos sintéticos y un Graph simulado. El consentimiento y la
entrega real se verifican después de configurar Entra y publicar con autorización.
La guía operativa está en [MICROSOFT365_SETUP.md](../MICROSOFT365_SETUP.md).
