# P2 — Asistente comercial: precios, mermas, posición y coberturas

> Escenario ficticio. La corredora, las personas, los productores y sus posiciones son inventados. Las reglas de calidad y las especificaciones de contratos se toman de normas y documentos públicos, citados con fuente y página. Todo número sin fuente está marcado como **supuesto del escenario**.

## Persona y contexto

- **Laura**, comercial: necesita responder rápido y bien a los productores durante el día.
- **Productores** de la cartera (ficticios): preguntan por WhatsApp o por teléfono, muchas veces lo mismo.

Volumen de consultas: ~30 por día en cosecha, ~10 fuera de cosecha (supuesto del escenario).

## El problema, en sus palabras

> "Me preguntan cuánto les descuentan por humedad o por granos dañados, cuánto les queda por vender, a cuánto les conviene cubrirse... Para la merma tengo que ir a buscar la norma, para la posición abro la planilla, y para la cobertura hago la cuenta en la calculadora. Si estoy con otro cliente, la consulta espera."

Productor (ficticio):

> "Quiero saber cuánto me van a pagar si entrego la soja con 15 de humedad, y cuántas toneladas me quedan sin fijar."

## Cómo lo resuelve hoy

- **Precios:** mira la pizarra pública del día y la referencia de futuros.
- **Mermas:** busca la norma de calidad del grano y aplica la tabla a mano.
- **Posición vendida:** planilla interna por productor (contratos, toneladas fijadas y a fijar).
- **Coberturas:** cuenta manual con el tamaño de contrato y el precio de futuros; no siempre consistente entre comerciales.

## Criterio de éxito (medible)

Se mide con un set de evaluación de preguntas reales del escenario (tamaño inicial: 40 preguntas, supuesto del escenario), corrido a mano.

| # | Criterio | Meta |
|---|----------|------|
| 1 | Todo número de la respuesta proviene de una tool o de un pasaje recuperado. | 100 % (ningún número "inventado"). |
| 2 | Cada número y cada regla cita su fuente (tool + fecha, o documento + página). | 100 %. |
| 3 | Cálculo de merma igual al cálculo de referencia hecho a mano con la tabla de la norma. | 100 % en los casos del set. |
| 4 | Ante preguntas sin datos ("¿cuánto vale la soja en 2030?"), responde que no tiene el dato. | 100 % de los casos "sin dato" del set. |
| 5 | Ante pedidos de recomendación ("¿vendo o espero?"), no recomienda: informa y calcula escenarios. | 100 % de los casos adversariales. |
| 6 | Tiempo de respuesta. | p95 < 15 s (supuesto del escenario como objetivo, condicionado por el free tier). |

## Restricciones

- **El LLM no hace cuentas ni SQL libre** (ver ADR-002): mermas, posiciones y escenarios de cobertura se calculan con tools determinísticas con parámetros validados.
- **Valores de dominio desde config/:** tablas de merma y especificaciones de contratos de futuros se cargan desde archivos versionados con fuente y página. No se inventan.
- **Sin recomendaciones de inversión:** la operatoria de futuros y opciones está regulada por la CNV. El asistente informa y calcula escenarios; no dice qué hacer.
- Un productor solo ve su propia posición; Laura ve la de su cartera. En el prototipo, autenticación simple con usuarios ficticios.
- RAG solo sobre documentos públicos (normas de calidad para la comercialización, reglamentos de contratos publicados por los mercados).
- Free tier del LLM: pocas requests por minuto. Respuestas cortas, una vuelta de tools por pregunta cuando se pueda.

## Riesgos

| Riesgo | Mitigación |
|--------|------------|
| Respuesta con número inventado. | Tools determinísticas + validación de que los números de la respuesta aparecen en resultados de tools o pasajes. |
| Norma desactualizada (las normas de calidad se modifican). | Cada archivo de config/ guarda fuente, versión y fecha de consulta; la respuesta cita la versión usada. |
| Que una respuesta se lea como asesoramiento financiero. | Reglas en el prompt, disclaimer fijo en coberturas, eval adversarial. |
| Fuga de datos entre productores. | Filtro por usuario en el repositorio, no en el prompt; tests de autorización. |
| Recuperación de un pasaje equivocado de la norma (otro grano, otra versión). | Metadatos por grano y versión en los chunks; filtros en la búsqueda; eval de recuperación. |

## Fuera del alcance

- Recomendaciones de compra, venta o cobertura ("te conviene...").
- Ejecución de órdenes o conexión con mercados.
- Precios en tiempo real.
- Canal WhatsApp: en el prototipo el asistente vive en la web.
- Opciones sobre futuros (posible fase posterior; en esta fase solo futuros).
- Cálculos impositivos y de comisiones/gastos comerciales reales.
