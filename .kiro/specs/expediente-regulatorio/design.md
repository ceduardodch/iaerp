# Diseño propuesto y operación del equipo

## Arquitectura
Base de referencia consultada: main 652091f. Tributario ya cuenta con evidencia privada por tenant y SHA-256, descargas firmadas y un expediente fiscal. Revisar backend/app/services/storage.py, backend/app/services/tax/evidence.py, backend/app/services/tax/dossier.py y backend/app/services/tax/monthly_summary.py. En esa versión filedAmounts es nulo. Validar el estado de main al iniciar el sprint.

- Catálogo de organismos, jurisdicciones y obligaciones por empresa. Expediente con identificador estable, período o referencia de trámite. La carpeta es una vista sobre esos datos. Un cambio de nombre conserva los enlaces.
- Una presentación agrupa documentos con funciones distintas. Distinguir nueva revisión interna, nueva presentación oficial y reemplazo de un anexo. Guardar quién confirmó, cuándo, referencia oficial y evidencia. Tratar las sustituciones concurrentes en transacción.
- Referenciar la evidencia tributaria en su ubicación actual. Para nuevos documentos reutilizar almacenamiento privado. Relación y validación de pertenencia por tenant. Verificar tipo y tamaño del archivo, registrar huella y conservar el original. Las cargas repetidas deben dar el mismo resultado; un archivo puede respaldar más de un expediente de la misma empresa.
- Administrador configura catálogo y roles; operador carga y clasifica; contador autorizado confirma y rectifica; lector y Grok consultan con permisos efectivos. Registrar accesos a archivos y cambios sensibles. Contenido de adjuntos se trata como dato al consultar desde IA.
- Contrato propuesto: búsqueda paginada y detalle de expediente para REST y MCP, con el mismo servicio de lectura. Respuestas resumidas con referencia a la fuente visible en IAERP. Separar campos calculados de declarados. La interfaz confirma importes extraídos y abre la fuente al lado.
- Migración inicial en modo simulación: inventario por empresa, huellas, enlaces huérfanos y estados heredados. Comparar conteos antes/después, reejecutar y comprobar idempotencia. Activar por empresa; rollback de visibilidad sin borrar respaldos.

## Mandato de cada agente
| Rol | Responsabilidad | Entrega al PM |
|---|---|---|
| Codex, PM e integrador | Prioriza historias, congela contratos, asigna archivos, resuelve decisiones y acepta o devuelve entregas. | Tablero, evidencia de pruebas, riesgos y decisiones por ticket. |
| Kiro, dominio e integraciones | Modelo, reglas de versión, migración, permisos, integración de Tributario y herramientas MCP. | Implementación acotada y pruebas de dominio, contrato y aislamiento. |
| Cursor, interfaz y QA | Explorador por carpetas, bandeja, detalle y pruebas del recorrido del contador. Revisión independiente de cambios de Kiro. | Cambios de interfaz con pruebas de componentes. En historias de Kiro, pruebas independientes de regresión y observaciones vinculadas al ticket. |
| Contador designado | Contrasta formularios, valores y reglas documentales del piloto. | Conformidad o discrepancia con casillero y documento de referencia. |

Codex asigna un ticket por ejecutor con objetivo, archivos permitidos, contrato aprobado y prueba de salida. Kiro y Cursor trabajan en copias aisladas cuando actúan a la vez. Si la regla de una sola sesión del proyecto sigue activa, se turnan para escribir y solo la revisión de lectura va en paralelo. El segundo agente revisa el diff; Codex reproduce los criterios y decide. Tablero: pendiente → listo → en ejecución → revisión → aceptado; bloqueado registra causa y responsable. Cada entrega reporta ticket, SHA, pruebas ejecutadas, hallazgos y próximo desbloqueo. Publicación posterior mediante release → PR → main → Coolify.


## QA por historia
El implementador entrega el cambio con sus pruebas unitarias. El otro agente recibe el criterio de aceptación y ejemplos antes del desarrollo, diseña al menos un caso que pueda refutar la solución y revisa el diff. Si detecta un defecto, entrega una prueba que lo reproduce; el implementador corrige y el revisor repite la prueba. Codex decide la aceptación con resultados reproducibles y CI verde.

| Historias | Implementa y prueba su código | QA independiente | Evidencia mínima para el PM |
|---|---|---|---|
| E02, E04, E06, E08, E09 | Kiro: dominio y servicios con pytest | Cursor | Unitarias de reglas y casos límite; integración para base, permisos y contrato MCP cuando corresponda. |
| E03, E05, E07 | Cursor: comportamiento de componentes con la herramienta del proyecto | Kiro | Caso normal, error y cambio de empresa. Playwright verifica el recorrido que cruza pantallas. |
| E10 | Cursor ejecuta E2E del piloto | Kiro revisa resultados del recorrido y los contratos; Codex reproduce los casos críticos | Informe de CI, datos sintéticos y resultado esperado/obtenido. El contador coteja los importes con la fuente. |

Ejemplo E08: un saldo verificado de USD 120,00 pertenece a la presentación de octubre. Cambiar una compra posterior no altera esa cifra; una sustitutiva verificada de USD 95,00 cambia la versión vigente y deja consultable la anterior. Un saldo explícito de USD 0,00 y un expediente sin formulario producen resultados distintos. Probar el aislamiento entre empresas mediante la API con dos identidades. Usar una prueba de base de datos para concurrencia, pues una prueba unitaria aislada no ejercita el bloqueo real.
