# Backlog · Expedientes regulatorios

Estimación inicial: tres iteraciones de una semana para el piloto, con Kiro y Cursor disponibles, una persona de contabilidad para validar y ambientes de prueba accesibles. Es una previsión; el PM recalibra al cerrar E01. Tamaños relativos: P pequeño, M medio, G grande. El avance real por historia se registra en [Avance del piloto](avance-piloto.md). Cada ticket técnico hereda el implementador, revisor y evidencia de la matriz «QA por historia» en [Diseño](design.md). Las pruebas forman parte del ticket desde el primer sprint.

| ID | Iteración / prioridad / tamaño | Ejecutor | Depende de | Entrega y prueba de aceptación |
|---|---|---|---|---|
| E01 | 1 / P0 / M | Codex + contador | — | Acordar matriz por empresa y organismo, campos y evidencias por obligación. Recorrer tres expedientes sintéticos (IVA, SCVS anual y trámite municipal) y uno sin acuse. |
| E02 | 1 / P0 / M | Kiro | E01 | Modelo y contratos de búsqueda, detalle y carga. Un ejercicio anual y un trámite sin período mensual se representan sin inventar fechas. Una petición cruzada entre empresas falla. |
| E03 | 1 / P0 / M | Cursor | E01 | Prototipo navegable con datos sintéticos. Desde la empresa activa, el contador encuentra declaración, anexos y acuse y distingue un período pendiente. |
| E04 | 1–2 / P0 / G | Kiro | E02 | Carga privada, vínculo a evidencia existente, huella y auditoría. Reintentar una carga no duplica contenido; RUC incompatible bloquea confirmación; RUC ilegible queda para revisión. |
| E05 | 2 / P0 / M | Cursor | E02, E03 | Explorador, filtros y bandeja. Cambiar de empresa vacía vista y selección; lector puede consultar pero no modificar; navegación por teclado y móvil comprobada. |
| E06 | 2 / P0 / G | Kiro | E04 | Registrar presentación, acuse y sustitutiva. Dos confirmaciones simultáneas dejan una única versión vigente; original y comprobante siguen consultables. |
| E07 | 2–3 / P0 / M | Cursor | E05, E06 | Detalle con versión vigente, fecha, responsable, fuente y faltantes. Un anexo reemplazado mantiene su historial; una declaración sin pago sigue visible. |
| E08 | 3 / P0 / M | Kiro | E06 | Lectura de valores 104 confirmados: saldo por componente, versión y referencia. Cambiar compras de marzo no altera la presentación histórica; faltante se distingue de cero. |
| E09 | 3 / P0 / M | Kiro | E06, E08 | MCP de solo lectura. Responde qué se presentó y qué falta, abre referencia con permisos del usuario; prueba negativa entre empresas y prueba con una sustitutiva. |
| E10 | 3 / P0 / M | Cursor + Codex | E07–E09 | E2E de los tres organismos y ensayo de migración reversible. Conteos y hashes coinciden; verificación independiente de permisos y conciliación del 104 por el contador. |
| E11 | Posterior / P1 / M | Kiro + Cursor | E10 | Matriz anual y avisos con calendario validado por empresa y cantón. Simular dos jurisdicciones y un requisito no aplicable. |
| E12 | Posterior / P2 / G | Kiro + Cursor | E10 | Extracción asistida e importadores por organismo. Archivo ambiguo permanece en revisión; ejecución repetida conserva historial y evita duplicados. |

## Primera asignación
**Kiro · E02**. Con la matriz de E01, entregar contrato y ejemplos JSON sintéticos de original, sustitutiva y falta de respaldo. Escribir en dominio y contratos solo después de revisión del PM. Reusar evidencia privada y auditoría.

**Cursor · E03**. Con la misma matriz, diseñar explorador y vista detalle en las plantillas de IAERP. Incluir navegación por empresa, período abierto y documentación faltante. Revisar con ejemplos sintéticos, sin acceso a portales ni a archivos fiscales de producción.

**Codex · control del piloto**. Aceptar E01 con el contador, congelar ejemplos de contrato y evaluar E02/E03 antes de integrar. Al cierre, reproducir en DATA-CLIP la consulta de saldo y en BTOB un intento de adjuntar evidencia de otra empresa. Para una empresa sin respaldo, la salida aprobada es «saldo declarado sin verificar». Cerrar con evidencia de pruebas, conformidad del piloto y lista de pendientes.

## Revisión inicial de herramientas
En la planificación inicial, Kiro efectuó una revisión de solo lectura en la sesión sess_f866f2a8-a04e-4ddd-8009-06492646d72f. Señaló el límite mensual de TaxPeriod, la necesidad de una cadena de sustituciones y el control de RUC/permisos. Se incorporaron en E02, E04 y E06. Sesión encontrada inicialmente en reposo, rama local release 2b8e0fc con cambios preexistentes; la base de implementación deberá sincronizarse con main. Cursor Desktop y su comando de editor están instalados. La invocación del agente de terminal falló al intentar instalar el ejecutable. La asignación E03 está preparada; su ejecución autónoma queda pendiente de validar el CLI o usar el agente del IDE.
