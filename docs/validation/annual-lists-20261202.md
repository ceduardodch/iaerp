# Facturas y Compras por año

## Alcance solicitado

Compras usa acordeones mensuales como Facturas. Ambas pantallas muestran el
total del año arriba a la derecha y permiten cambiar el año; al entrar se usa
el año actual de Ecuador. Se conserva el diseño y las acciones ERP.

El trabajo parte de `86c1e24` en una copia aislada. Los cambios previos de la
copia principal quedan intactos. La autorización previa del usuario cubre
push, PR, merge y publicación por Coolify; la promoción espera los controles
y las revisiones del candidato.

## Criterios de aceptación

- Año inicial según `America/Guayaquil`, incluido el cambio de año UTC/Ecuador.
- Otro año actualiza meses, filas, conteos y totales, también si está vacío.
- Los agregados abarcan todos los documentos, aunque un mes supere 100 filas.
- Las páginas de cada mes no omiten ni repiten documentos al continuar.
- Facturas conserva notas de crédito y estados del listado; el total documental
  no se presenta como venta neta. Compras excluye anuladas del total vigente.
- Monedas separadas y decimales exactos, incluidos importes grandes.
- Filtros y proveedor/cliente se aplican en el servidor y dentro de la empresa
  autenticada. Las consultas exigen los permisos del listado correspondiente.
- Cambiar año/filtros descarta selecciones y respuestas anteriores; los fallos
  de resumen o página tienen error y reintento, sin mostrar un cero ficticio.
- Acordeones y selector operables por teclado; controles legibles en móvil.
- Consultas previas de iOS y criterios fiscales conservados.

## Validación

- Candidato conjunto: **1.223 pruebas backend correctas**, 30 omisiones previas,
  PostgreSQL 17 y Redis aislados, 324,24 s. Se comprobó la ruta importada con
  `PYTHONPATH=.` para probar la copia aislada.
- Catorce pruebas específicas de listados anuales correctas: empresas, permisos,
  fechas, paginación, filtros, monedas y metadatos fiscales entre ejercicios.
- Treinta y cuatro recorridos nuevos de interfaz correctos en escritorio/móvil;
  el revisor independiente repitió los 34 y validó importes grandes sin pérdida
  decimal. Sin hallazgos P0/P1 en esa revisión.
- Lint y tipos del servidor correctos; contratos y referencias YAML válidos.
- Se revisaron las capturas sintéticas de Facturas/Compras en escritorio y móvil
  y las consultas nuevas del servidor local real.

- Regresión completa conjunta: **512 recorridos de interfaz correctos**, cuatro
  omitidos del acceso OIDC, en 5 minutos; OIDC tiene su job específico en CI.
- Build y lint frontend correctos, con tres avisos previos. Revisión independiente
  del alcance completo sin P0/P1: 34 E2E anuales y 18 de Tributario/Expedientes.

Publicado por PR #122 y ajuste de CI en PR #123. Sólo datos sintéticos en
pruebas y capturas. La validación pública confirmó las consultas anuales en el
esquema, autenticación obligatoria, web nueva y recursos de Compras/Facturas.
Los nueve jobs del intento 1 del flujo 46943814359 constan correctos, incluido Coolify;
el estado global sufrió una cancelación tardía por un reintento duplicado
reactivado durante el incidente de GitHub. Ver el cierre de
[Tributario y Expedientes](tax-regulatory-20261202.md).
