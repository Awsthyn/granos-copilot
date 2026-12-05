# P1 — Informe diario de mercado para productores

> Escenario ficticio. La corredora, las personas y los números marcados como **supuesto del escenario** son inventados para este prototipo. Los datos de mercado, cuando se usen, salen de fuentes públicas citadas.

## Persona y contexto

**Laura**, comercial de la mesa de una corredora de granos ficticia de la zona núcleo. Atiende una cartera de productores medianos que le piden "cómo está el mercado" antes de salir al campo. Arranca el día temprano y a las 8:00 ya está al teléfono cerrando negocios.

- Cartera: ~120 productores (supuesto del escenario).
- Canal actual: mail y mensajes individuales.
- Granos que más le consultan: soja, maíz y trigo; girasol en temporada.

## El problema, en sus palabras

> "Todas las mañanas pierdo casi una hora juntando precios de tres o cuatro lados, pasándolos a mano a un mail y mandándolo. Si me equivoco en un número, el productor me llama enojado o, peor, decide con un dato mal. Y el día que llego tarde, el informe sale tarde."

## Cómo lo resuelve hoy

1. Abre las páginas públicas de precios de referencia (pizarra del día hábil anterior) y de ajustes de futuros.
2. Copia los valores a una planilla y calcula variaciones contra el día anterior a mano.
3. Escribe dos o tres líneas de comentario de mercado.
4. Pega todo en un mail y lo manda a la lista.

Tiempo estimado: 45–60 minutos por día (supuesto del escenario). Errores de transcripción: "uno o dos por mes" según Laura (supuesto del escenario).

## Criterio de éxito (medible)

| # | Criterio | Cómo se mide |
|---|----------|--------------|
| 1 | El informe sale a las **7:30 (hora Argentina) sin intervención humana 5 días hábiles seguidos**. | Log de ejecuciones de n8n + timestamp de envío. |
| 2 | **Ningún número del informe difiere de la fuente.** | Validación automática: cada número del informe se compara contra el dato crudo guardado; el informe no se envía si hay diferencias. |
| 3 | Cada número del informe indica **fuente y fecha del dato**. | Revisión del template + test. |
| 4 | Si una fuente falla, **Laura recibe un aviso antes de las 7:45** y el informe no sale con datos incompletos sin marcarlo. | Rama de error de n8n, probada con una fuente caída simulada. |
| 5 | El comentario generado por el LLM **no contiene recomendaciones de compra o venta**. | Eval con casos adversariales + chequeo de reglas antes de enviar. |
| 6 | Laura dedica **menos de 5 minutos** por día al informe (supuesto del escenario como objetivo). | Autorreporte durante la prueba. |

## Restricciones

- **Datos solo públicos o ficticios.** Nada de datos propietarios ni de terceros sin permiso de uso.
- Los precios de referencia se publican con el cierre del día hábil anterior: el informe de las 7:30 informa ese cierre, no precios en tiempo real.
- Días no hábiles y feriados: no se envía informe (o se envía uno que lo aclara). Requiere un calendario de días hábiles.
- Infra gratuita: la API en Render Free se duerme por inactividad; n8n tiene que despertarla y reintentar antes de la hora de envío.
- n8n corre self-hosted en Docker local: si la máquina está apagada, no hay informe. Aceptable para un prototipo; se documenta.
- Cuota limitada del free tier del LLM: una sola generación por día, con reintentos acotados.

## Riesgos

| Riesgo | Mitigación |
|--------|------------|
| La fuente cambia el formato de la página o deja de publicar. | Parsers con tests sobre fixtures guardados; la validación corta el envío y avisa. |
| Términos de uso de la fuente no permiten scraping/redistribución. | Revisar términos antes de implementar; si no se puede, usar datos ficticios marcados como ilustrativos. |
| El LLM "alucina" un número en el comentario. | El LLM recibe los números ya calculados y no puede introducir números nuevos: se valida que todo número del texto exista en los datos de entrada. |
| El comentario suena a recomendación ("vendé hoy"). | Prompt con reglas + filtro post-generación + eval adversarial. La operatoria de futuros está regulada por la CNV. |
| Render dormido a las 7:29. | Llamada de warm-up a las 7:15 con reintentos. |

## Fuera del alcance

- Envío por WhatsApp (requiere API de WhatsApp Business y aprobación de plantillas).
- Precios en tiempo real o intradiarios.
- Personalización del informe por productor.
- Análisis técnico, pronósticos de precio o recomendaciones de cualquier tipo.
- Alta y baja de suscriptores desde la UI (en el prototipo, lista fija en configuración).
