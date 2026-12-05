# P3 — Carga de confirmaciones de venta

> Escenario ficticio. La corredora, las contrapartes y todos los documentos de ejemplo son inventados y se generan para el prototipo. Todo número sin fuente está marcado como **supuesto del escenario**.

## Persona y contexto

**Martín**, operaciones (back office) de la corredora ficticia. Recibe las confirmaciones de venta de los negocios que cerró la mesa y las carga en el sistema interno para seguimiento de entregas, liquidaciones y posición.

- Volumen: ~25 confirmaciones por día en cosecha, ~8 fuera de cosecha (supuesto del escenario).
- Formatos: PDF adjunto a un mail (la mayoría), cuerpo del mail en texto, ocasionalmente un PDF escaneado.
- Cada contraparte usa su propio formato.

## El problema, en sus palabras

> "Me paso la mañana copiando de PDFs: grano, toneladas, precio, moneda, lugar y período de entrega, condiciones de pago. Cada comprador lo manda distinto. Si cargo mal una cantidad o una fecha, el error aparece semanas después, cuando ya es caro corregirlo."

## Cómo lo resuelve hoy

1. Abre el mail y el adjunto.
2. Carga campo por campo en el sistema interno.
3. Controla "a ojo" contra lo que le pasó la mesa.

Tiempo estimado: ~10 minutos por confirmación (supuesto del escenario). Tasa de error de carga: ~2 % de las confirmaciones (supuesto del escenario).

## Criterio de éxito (medible)

Se mide sobre un set de 30 confirmaciones ficticias con formatos variados y valores esperados etiquetados (tamaño del set: supuesto del escenario).

| # | Criterio | Meta |
|---|----------|------|
| 1 | **Ninguna confirmación entra a la base sin revisión y aprobación humana.** | 100 % (garantizado por diseño y por test). |
| 2 | Exactitud por campo en los campos críticos (grano, toneladas, precio, moneda, período de entrega). | ≥ 95 % antes de la revisión (supuesto del escenario como objetivo). |
| 3 | Toda inconsistencia detectable por regla se marca antes de la revisión (toneladas ≤ 0, fecha de entrega anterior a la de cierre, moneda desconocida, duplicado). | 100 % de los casos sembrados en el set. |
| 4 | Tiempo de Martín por confirmación. | < 2 minutos (supuesto del escenario como objetivo). |
| 5 | Cada corrección de Martín queda registrada (campo, valor extraído, valor corregido). | 100 %; se usa como señal de calidad del extractor. |

## Restricciones

- **Revisión humana obligatoria** (ver ADR-003): la extracción propone, Martín aprueba o corrige.
- Esquema de salida estricto (Pydantic): si el LLM no devuelve un objeto válido, la confirmación va a revisión manual, no se "arregla" en silencio.
- Validaciones determinísticas en código, no en el prompt.
- Documentos de ejemplo 100 % ficticios. Nunca se suben confirmaciones reales al repo ni a un LLM.
- Render Free tiene disco efímero: los PDFs subidos no se guardan en disco local de la API (se guardan en la base o se descartan después de procesar).
- Límite de memoria de 512 MB: nada de OCR pesado ni modelos locales en la API.

## Riesgos

| Riesgo | Mitigación |
|--------|------------|
| Extracción plausible pero equivocada (p. ej., toneladas vs. quintales). | Validaciones de rango y unidad; el campo se resalta si la confianza es baja o la regla falla. |
| PDF escaneado de mala calidad. | Se marca como "requiere carga manual"; no se fuerza la extracción. |
| Duplicados (el mismo negocio llega dos veces). | Regla de duplicado por contraparte + grano + toneladas + fecha. |
| Martín aprueba sin mirar ("clic, clic, clic"). | La UI exige revisar los campos marcados; se mide el tiempo de revisión y la tasa de correcciones. |
| Datos personales o comerciales en los documentos. | Solo documentos ficticios en el prototipo; política explícita en el README. |

## Fuera del alcance

- Lectura automática del buzón de mail (en el prototipo, carga manual del PDF o pegado del texto; la lectura de buzón queda como extensión vía n8n).
- Integración con sistemas contables o registros oficiales.
- Firma, envío o generación de confirmaciones.
- OCR de documentos manuscritos.
- Contratos de canje o con condiciones no estándar.
