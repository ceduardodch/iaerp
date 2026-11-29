# Expedientes regulatorios · piloto local del 28 de noviembre de 2026

La entrada en IAERP es **Operaciones → Expedientes regulatorios** una vez desplegada esta versión. El explorador organiza documentos por empresa, organismo, obligación y período. Admite PDF, consulta privada de respaldos y confirmación por un responsable autorizado. Los expedientes SRI de IVA pueden vincularse a un período mensual existente. El resumen tributario consulta la presentación vigente y conserva las referencias al PDF y la página.

| Trabajo | Resultado verificable |
| --- | --- |
| E01 | Kiro entregó la [matriz de cuatro perfiles](matriz-piloto.md). Contabilidad debe validar las obligaciones de cada empresa. |
| E02–E09 | Codex integró modelo, migración, API, explorador y dos consultas MCP de lectura. Se preservan original y sustitutivas. Una discrepancia de RUC impide confirmar. |
| QA con Kiro | Cuatro pruebas automatizadas cubren ausencia de presentación, aislamiento entre empresas, cero explícito y sustitución con nuevo respaldo. |
| Revisión con Cursor Desktop | Propuso tres criterios documentales sobre versión vigente, cero frente a ausencia y aislamiento de documentos. La navegación entre empresas requiere autorización independiente en la empresa de destino. |
| E10 | 63 pruebas focalizadas pasaron. Quedó pendiente una prueba de concurrencia que requiere PostgreSQL. La compilación del frontend, lint, tipos y validación de contratos pasaron. Los navegadores locales cerraron antes de ejecutar la prueba de interacción. |
| E11–E12 | Calendario, avisos, extracción asistida e importadores siguen en el [backlog](tasks.md). |

Para publicar todavía se requiere validar la migración y concurrencia en PostgreSQL, ejecutar la navegación en un navegador de CI, cotejar el primer expediente con contabilidad y verificar el acceso delegado desde Grok en el entorno desplegado. La verificación del RUC del piloto requiere un PDF con texto legible. Las pruebas usaron datos sintéticos.

Suite completa del backend: 1.080 aprobadas, 43 omitidas y dos fallos reproducidos también en la versión base, en la comprobación de salud de dependencias y en la identificación duplicada de nómina.

## Validación en el PR 118

En el primer corte del PR, GitHub Actions validó las migraciones PostgreSQL, la autenticación OIDC y la pila completa. Con PostgreSQL y Redis activos la suite del backend aprobó 1.095 pruebas y omitió 30. Chromium aprobó 434 pruebas, incluidas las cuatro de expedientes en escritorio y móvil. Cursor señaló la posible reutilización de documentos de una versión anterior al registrar una tercera presentación. El cambio correctivo requiere repetir CI antes de publicar.
