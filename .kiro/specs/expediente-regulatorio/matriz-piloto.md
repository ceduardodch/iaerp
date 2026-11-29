# E01 · Matriz piloto de obligaciones

Ticket E01 de [Backlog](tasks.md). Estado: **propuesta de dominio, pendiente de validación del contador**. Autor: Kiro (análisis de dominio). Base: [Requisitos](requirements.md) y [Diseño](design.md).

Este documento no afirma que una empresa tenga una obligación legal. Las obligaciones se asignan por **perfil fiscal y societario**, no por nombre ni por razón social. Cada fila es una obligación **candidata** que el contador confirma, descarta o marca como «no aplica» para cada empresa. Mientras no haya confirmación, IAERP la muestra como «sin confirmar» y no genera faltantes por ella.

## 1. Perfiles del piloto

El piloto cubre cuatro empresas. Ninguna se asigna aquí a un perfil: la asignación es el primer punto de validación (V01). Los perfiles describen combinaciones de atributos que cambian la matriz.

| Perfil | Atributos que lo definen (todos a confirmar) |
|---|---|
| P1 · Sociedad bajo control de la SCVS, con empleados | Persona jurídica, régimen general, sujeta a control de la Superintendencia, con nómina en relación de dependencia, domicilio en un cantón. |
| P2 · Sociedad bajo control de la SCVS, sin empleados | Igual que P1, pero sin nómina. Puede tener establecimientos en un segundo cantón. |
| P3 · Persona natural obligada a llevar contabilidad | Persona natural con actividad económica, obligada a contabilidad, sin control de la SCVS. |
| P4 · Persona natural no obligada a llevar contabilidad | Persona natural con actividad económica en un régimen que puede cambiar la frecuencia del IVA (por ejemplo, semestral). |

Atributos que IAERP debe guardar por empresa, porque de ellos depende la aplicabilidad: tipo de contribuyente, régimen tributario, obligación de llevar contabilidad, control societario, existencia de nómina, cantones con establecimiento y fecha desde la cual rige cada atributo. Un cambio de régimen no reescribe expedientes anteriores.

## 2. Matriz propuesta

Leyenda: **C** candidata para el perfil · **—** no se propone · **?** depende de un atributo a confirmar. La frecuencia es la usual a confirmar, no un plazo legal.

| Organismo | Obligación o trámite | Frecuencia propuesta | P1 | P2 | P3 | P4 | Documentos esperados | Campos mínimos del expediente |
|---|---|---|---|---|---|---|---|---|
| SRI | Declaración de IVA (formulario 104) | Mensual; semestral si el régimen lo permite | C | C | C | C (? frecuencia) | Declaración presentada, comprobante electrónico de recepción (acuse), comprobante de pago si hay valor a pagar | Período, versión (original o sustitutiva y número), fecha de presentación, número de formulario o referencia oficial, importes verificados por casillero, saldo de crédito tributario de cierre por componente |
| SRI | Retenciones en la fuente (formulario 103) | Mensual | C | ? | ? | ? | Declaración, acuse, pago | Período, versión, referencia oficial, total retenido |
| SRI | Anexo transaccional simplificado (ATS) | Mensual o semestral | C | C | ? | ? | XML del anexo, acuse de carga, informe de errores si lo hubo | Período, versión del anexo, huella del XML, estado de la carga |
| SRI | Impuesto a la renta anual | Anual | C (sociedad) | C (sociedad) | C (persona natural) | C (persona natural) | Declaración, acuse, pago o convenio | Ejercicio, versión, referencia oficial, base imponible e impuesto causado verificados |
| SRI | Anexo de relación de dependencia (RDEP) | Anual | C | — | ? | ? | XML del anexo, acuse | Ejercicio, número de empleados reportados, huella |
| SRI | Anexo de accionistas y administradores | Anual | C | C | — | — | Anexo, acuse | Ejercicio, fecha de corte societario |
| SCVS | Estados financieros e información anual | Anual | C | C | — | — | Estados financieros, informe de gerencia, nómina de socios o accionistas, acuse de carga, documentos rectificatorios si los hubo | Ejercicio, tipo (original o rectificatoria), fecha de carga, referencia del trámite, lista de anexos con su estado |
| Municipio | Patente municipal | Anual por cantón | C | C | C | ? | Declaración o formulario, título de crédito, comprobante de pago | Cantón, ejercicio, número de trámite, establecimiento |
| Municipio | Impuesto sobre activos totales (1,5 por mil) | Anual por cantón | ? | ? | ? | — | Declaración, comprobante de pago | Cantón, ejercicio, base declarada |
| Municipio | Licencia o registro de funcionamiento (por ejemplo LUAE o RAET en Quito) | Eventual o anual, según el cantón | ? | ? | ? | ? | Solicitud, resolución o licencia emitida, comprobante | Cantón, número de trámite, fecha de emisión, vigencia si consta |

Reglas que acompañan a la matriz:

- La aplicabilidad se guarda por empresa, obligación y, si corresponde, cantón, con fecha desde y hasta. «No aplica» es un estado explícito con motivo; no es lo mismo que una fila ausente.
- Una obligación municipal existe por cada cantón con establecimiento confirmado. Un segundo cantón genera filas propias, sin copiar documentos.
- El catálogo de documentos esperados es configurable. Lo de esta tabla es la plantilla inicial; el contador la ajusta por empresa.

## 3. Representación del período

| Tipo | Ejemplo | Cómo se identifica | Qué no se hace |
|---|---|---|---|
| Mensual | IVA de octubre de 2026 | Año y mes | — |
| Semestral | IVA del primer semestre de 2026 | Año y semestre (1 o 2) | No se divide en seis meses ficticios |
| Anual | Información financiera 2025 ante la SCVS | Ejercicio | No se le asigna un mes |
| Eventual o trámite | Licencia de funcionamiento | Cantón y número de trámite; fecha del trámite si consta | No se inventa período ni fecha de vencimiento |

La fecha de vencimiento es opcional en todos los casos. Si no está confirmada, el expediente la muestra como «sin calendario validado» (se resuelve en E11).

## 4. Estados que se muestran por separado

Según el punto 3 del recorrido de [Requisitos](requirements.md), cada expediente muestra tres ejes independientes:

1. **Preparación**: sin iniciar · en preparación · lista para presentar.
2. **Presentación**: no presentada · presentada sin respaldo · presentada con acuse.
3. **Vigencia de la versión**: vigente · sustituida (consultable) · anulada internamente.

Grado de verificación de cada importe: *verificado contra el formulario* (con versión y página o casillero), *declarado sin verificar* (registrado sin documento oficial), *calculado por IAERP* (preparación, nunca se presenta como declarado) y *ausente*. Un cero explícito verificado es un valor; un dato ausente no es cero.

## 5. Datos sintéticos

Todos los datos son ficticios y sirven solo para pruebas, ejemplos de contrato y el prototipo. No corresponden a ninguna persona o empresa. Las pruebas automatizadas generan RUC con formato válido mediante sus fixtures; aquí se usan marcadores.

| Código | Perfil | Razón social sintética | RUC | Cantones |
|---|---|---|---|---|
| EMP-A | P1 | Comercial Andina Demo S.A.S. | `RUC-SINT-A` | Quito |
| EMP-B | P2 | Servicios Pacífico Demo S.A.S. | `RUC-SINT-B` | Quito y Guayaquil |
| EMP-C | P3 | Consultor Demo Contabilidad | `RUC-SINT-C` | Cuenca |
| EMP-D | P4 | Emprendedor Demo | `RUC-SINT-D` | Quito |

Importes de referencia (USD), alineados con el ejemplo E08 de [Diseño](design.md): saldo de crédito tributario verificado de 120,00 en la original de octubre; 95,00 en la sustitutiva; 0,00 explícito en un período sin saldo.

## 6. Recorridos sintéticos

### R1 · IVA mensual con sustitutiva (EMP-A, SRI, IVA, 2026, octubre)

1. El operador abre EMP-A / SRI / IVA / 2026 / Octubre. El expediente existe con preparación «lista para presentar».
2. Carga la declaración original y el acuse de recepción. IAERP registra la huella de ambos archivos y comprueba que el RUC del acuse sea `RUC-SINT-A`.
3. El contador autorizado confirma la presentación: versión original, fecha, referencia oficial y saldo de crédito tributario de cierre de 120,00, con casillero y página del formulario.
4. Más tarde se presenta una sustitutiva. El contador la registra con motivo, fecha, acuse propio y saldo de 95,00.
5. **Resultado esperado**: la sustitutiva queda vigente; la original y su acuse siguen consultables como «sustituida». La apertura de noviembre compara contra 95,00. Modificar una compra de octubre en Tributario no cambia ninguna de las dos cifras presentadas.
6. **Prueba negativa**: un acuse con el RUC `RUC-SINT-B` bloquea la confirmación en EMP-A.

### R2 · Información anual ante la SCVS con anexo reemplazado (EMP-B, SCVS, ejercicio 2025)

1. El operador abre EMP-B / SCVS / Información financiera anual / 2025. El expediente no tiene mes.
2. Carga estados financieros, informe de gerencia, nómina de socios y el acuse de carga. Falta un anexo esperado; el expediente lo lista como faltante.
3. El anexo se carga después. Luego se detecta un error y se reemplaza solo ese anexo, sin presentar de nuevo el conjunto.
4. **Resultado esperado**: el anexo reemplazado conserva su historial y su huella anterior; los demás documentos y el acuse original no cambian. Si en lugar de eso se presenta un estado rectificatorio, queda como nueva versión vigente del expediente y la original sigue consultable.
5. **Prueba de distinción**: «reemplazo de anexo» y «nueva presentación oficial» producen registros distintos.

### R3 · Trámite municipal eventual en dos cantones (EMP-B, Municipio)

1. El operador elige EMP-B / Municipio / Guayaquil / Licencia de funcionamiento. No hay período: se identifica por el número de trámite sintético `TRAM-GYE-0001`.
2. Carga la solicitud y la resolución emitida. La vigencia no consta en el documento y queda vacía, sin fecha inventada.
3. En Quito, la misma obligación está marcada «no aplica» con motivo «sin establecimiento confirmado en el cantón» (dato a validar).
4. **Resultado esperado**: la vista anual muestra un trámite completo en Guayaquil y ningún faltante en Quito. La búsqueda por cantón separa ambos.

### R4 · Caso sin respaldo (EMP-D, SRI, IVA, primer semestre de 2026)

1. El expediente semestral tiene una confirmación histórica registrada sin declaración ni acuse, con un saldo anotado.
2. Solo existe un comprobante de pago.
3. **Resultado esperado**: la presentación figura como «presentada sin respaldo» y el saldo como «declarado sin verificar», con su origen. El comprobante de pago no cambia ese estado. El expediente indica que faltan la declaración y el acuse.
4. **Consulta MCP esperada** ante «¿qué saldo de IVA tiene EMP-D para el siguiente período?»: responde «saldo declarado sin verificar», cita el expediente y nombra los documentos que faltan. No presenta el valor como verificado.

## 7. Decisiones propuestas

| ID | Decisión |
|---|---|
| D01 | La aplicabilidad de cada obligación es un dato confirmado por empresa, con vigencia en el tiempo. Nunca se deduce del nombre, del RUC ni de otra empresa. |
| D02 | El período admite cuatro tipos: mensual, semestral, anual y trámite. La fecha de vencimiento es opcional. |
| D03 | Una presentación oficial y un reemplazo de anexo son operaciones distintas. Solo la primera cambia la versión vigente. |
| D04 | Una sustitutiva o rectificatoria nunca modifica la original: crea una versión nueva encadenada a la anterior, con motivo, fecha y acuse propios. |
| D05 | Un comprobante de pago respalda el pago, no la presentación. |
| D06 | Los importes guardan grado de verificación, casillero, moneda, período, versión y página. Cero explícito y ausencia son estados distintos. |
| D07 | El RUC del documento debe coincidir con el de la empresa activa para confirmar. Un RUC ilegible deja el documento en revisión, sin bloquear la carga (según E04). |
| D08 | Las obligaciones municipales se registran por cantón. Un cantón sin establecimiento confirmado queda «no aplica» con motivo, no como ausente. |
| D09 | Una obligación sin confirmar no genera faltantes ni avisos hasta que el contador la valide. |

## 8. Puntos pendientes de validación del contador

| ID | Pregunta | Afecta a |
|---|---|---|
| V01 | Qué perfil corresponde a cada una de las cuatro empresas del piloto, con régimen, obligación de contabilidad, control societario y nómina. | Toda la matriz |
| V02 | Frecuencia del IVA y del ATS para cada empresa, y desde qué fecha. | R1, R4, E02 |
| V03 | Qué obligaciones marcadas «?» aplican a cada empresa (formulario 103, ATS, RDEP, impuesto sobre activos totales, licencia municipal). | Matriz |
| V04 | Cantones con establecimiento y trámites municipales que corresponden en cada uno. | R3, E11 |
| V05 | Casilleros del formulario 104 que se deben registrar como verificados para seguir el saldo de crédito tributario por componente. | E08 |
| V06 | Qué documento acepta como respaldo suficiente de una presentación ante cada organismo (acuse, formulario con sello, comprobante de carga). | Estados de presentación, R4 |
| V07 | Lista de anexos esperados en la información anual de la SCVS y cuáles pueden reemplazarse sin una nueva presentación. | R2, E06 |
| V08 | Si un saldo «declarado sin verificar» puede usarse como apertura del siguiente período o debe bloquearse hasta tener respaldo. | R4, E08, E09 |
| V09 | Plazos de cada obligación, que se dejan para E11 y no se usan en el piloto. | E11 |
