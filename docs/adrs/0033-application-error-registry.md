# ADR 0033 — Historial general de errores

- Estado: Accepted para desarrollo y validación. Publicación autorizada por el
  usuario; exige revisión independiente y CI/Coolify correctos.
- Fecha: 2026-12-08, America/Guayaquil.
- Alcance: API, interfaz, procesos en segundo plano y consulta de errores de carga.

## Decisión

Un servicio común registra metadatos técnicos en `application_errors` y emite
`app.error` JSON. Guarda fecha, fuente, nivel, código, clase conocida y correlación
UUID. En API conserva método, estado HTTP y plantilla de ruta del servidor;
nunca copia URL recibida, parámetros, cuerpos, cabeceras, mensajes de excepción,
trazas con datos, XML, nombres de archivo ni credenciales.

La API registra rechazos autenticados y errores de servidor. Las respuestas 4xx
anónimas quedan en los logs de acceso, sin llenar la base con cada exploración.
Celery observa fallos y reintentos mediante señales; el despachador observa fallos
de publicación y del grupo de tareas. No cambia las políticas de reintento.
La empresa de un trabajo proviene de su evento persistido, nunca de sus argumentos.
Los errores técnicos sin empresa validada quedan globales y fuera del panel.

La interfaz reporta sólo UUID del evento, origen y clase de una lista cerrada,
sin texto ni stack. `context:read` permite este reporte técnico autenticado; no
habilita leer logs ni efectuar cambios de negocio. Hay deduplicación por empresa
y evento y un máximo de 60 reportes por minuto, serializado con bloqueo del tenant.
Los rechazos del propio canal no generan nuevas filas de diagnóstico.

`GET /ops/errors` y `/ops/errors/export` requieren `operations:read` de la empresa
autenticada. Unen errores generales, las causas fiscales del ADR 0032 y fallos
terminales previos de `dead_letters`. Nunca exponen mensajes ni payloads de estos
fallos antiguos: sólo una causa fija. No se amplían permisos de cuentas técnicas.
La web ofrece Administración → Errores, fechas, fuente, páginas y descarga JSON.
La exportación entrega hasta 5.000 registros y declara si quedó truncada; los
resultados usan `Cache-Control: no-store`.

## Fallos del diagnóstico

La persistencia usa transacción independiente y un plazo máximo de dos segundos;
el evento JSON se emite antes. Un sink roto no impide intentar el otro ni cambia
el resultado original de negocio. La captura fiscal marca el contexto de petición
para evitar duplicar el mismo fallo como un HTTP genérico.

Desde el chat, el operador usa el exportador SSH de sólo lectura del ADR 0032,
ampliado al catálogo general. Sólo descarga metadatos seguros de API, worker,
scheduler e importador de los contenedores actuales. No acepta comandos, SQL ni
rutas remotas libres y no guarda logs crudos.

## Límites

El historial comienza al publicar; no reconstruye errores que nunca se guardaron.
El panel reúne fallos con una empresa validada. Errores globales y fallos locales
del importador antes de llamar a IAERP se consultan por el diagnóstico del operador.
La desconexión de un navegador impide enviar sus errores hasta recuperar conexión;
no se promete captura de todos los cierres de proceso o fallos de red del cliente.
Los logs de contenedor dependen de su rotación y del despliegue; la base conserva
su historial mientras no se aplique una política explícita de retención.

## Validación

Automatizar separación de empresas y permisos, exportación y límites, fechas con
zona, mensajes canario, duplicados concurrentes, cuota, errores de logger/base,
correlación HTTP y tenant del worker. La UI prueba teclado, axe, descarga de un
archivo real, cambio de empresa y estados de carga, vacío y error. Migraciones
PostgreSQL verifican upgrade, downgrade y ausencia de deriva.
