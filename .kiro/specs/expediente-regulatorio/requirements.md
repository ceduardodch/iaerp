# Expedientes regulatorios de IAERP
Plan de producto · 28 de noviembre de 2026 · PM e integración: Codex. Estado: propuesto para desarrollo.

## La pregunta que debe responder
Al abrir una empresa y un período, Carlos o su contador deben poder saber qué se presentó, ante qué organismo, qué versión está vigente y dónde está el respaldo. Grok debe poder contestar la misma pregunta citando el expediente. Primer caso de aceptación: identificar el saldo de IVA para el siguiente período de DATA-CLIP y rastrearlo al casillero de la declaración vigente.

## Benchmark y decisiones
| Referente | Práctica documentada | Decisión para IAERP |
|---|---|---|
| Odoo Documents | Carpetas jerárquicas, etiquetas y acceso por carpeta | Navegar por carpetas familiares y filtrar por obligación, estado o responsable. La empresa activa delimita toda consulta. |
| SharePoint | Historial de versiones y aprobación del contenido | Separar revisión interna de presentación ante un organismo. Mantener la versión presentada aunque después cambie la contabilidad. |
| Paperless-ngx | Tipos documentales, campos personalizados y clasificación por flujo | Bandeja de entrada para archivos incompletos. Clasificación asistida con confirmación para RUC, período y organismo. |
| Portales ecuatorianos | El SRI contempla declaraciones sustitutivas. La SCVS distingue estados originales, rectificatorios y sus anexos. Quito tiene trámites propios como el RAET. | Relacionar versiones y anexos. Registrar cantón y catálogo aplicable a cada empresa. El contador valida obligaciones y calendario. |

Fuentes consultadas: [Odoo](https://www.odoo.com/documentation/saas-17.4/applications/productivity/documents.html), [Microsoft](https://learn.microsoft.com/en-us/sharepoint/governance/versioning-content-approval-and-check-out-planning), [Paperless-ngx](https://docs.paperless-ngx.com/usage/), [SRI](https://www.sri.gob.ec/desbloqueo-de-declaraciones-sustitutivas), [SCVS](https://www.supercias.gob.ec/servicios.php.html), [Municipio de Quito](https://pam.quito.gob.ec/MDMQ_Tramites/Operativas/FrmFichaTramite?codtt=63).

## Recorrido y alcance
1. Elegir empresa. Navegar por organismo → obligación o trámite → ejercicio → período o número de trámite. Ejemplo: DATA-CLIP / SRI / IVA / 2026 / Octubre. Para SCVS, abrir información financiera anual. Para Municipio, elegir primero el cantón. Vista anual transversal por estado y por faltantes.
2. Crear expediente o vincular evidencia existente. Admitir declaración, acuse, anexo, comprobante de pago y comunicación oficial. Para cada obligación, configurar documentos esperados, responsable y frecuencia mensual, semestral, anual o eventual. Un requisito puede no aplicar.
3. Mostrar por separado preparación, presentación respaldada y vigencia. Una confirmación histórica sin soporte conserva su origen. Un comprobante de pago por sí solo no verifica una declaración. Una sustitutiva conserva el original, motivo, fecha y respaldo propios.
4. Guardar cada importe verificado con código y etiqueta del casillero, moneda, período y referencia a la versión y página del formulario. Diferenciar cero explícito de dato ausente. Para el IVA comparar por componente el cierre de un período con la apertura del siguiente y señalar discrepancias. El saldo de cierre se consulta en un período concreto.
5. Buscar por empresa activa, organismo, cantón, obligación, período, estado o texto. Grok devuelve fuente, período, versión y grado de verificación. Ante una pregunta sin respaldo debe indicar qué documento falta.
6. El MVP incluye archivo manual y vinculación con Tributario para cuatro empresas. Importación automática desde portales, OCR general, notificaciones y comparaciones avanzadas quedan en una segunda entrega. El repositorio es funcionalidad de IAERP; Git almacena únicamente código y ejemplos sintéticos.
