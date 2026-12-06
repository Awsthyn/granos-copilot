# Evals

Miden el sistema con el **proveedor real** (gastan cuota). No corren en CI ni en `pytest`: se corren a mano y dejan el resultado en [RESULTS.md](RESULTS.md).

```bash
uv run python -m evals.run agent --check     # sin LLM: resuelve los hechos esperados contra la base
uv run python -m evals.run all               # agente, extracción e informe
uv run python -m evals.run extraction --pause 10
uv run python -m evals.run agent --fresh     # descarta lo guardado para este prompt y modelo
```

Necesita `DATABASE_URL_READONLY` (o `DATABASE_URL`) con los datos cargados y la clave del proveedor elegido en `LLM_PROVIDER`. Los evals **no escriben** en la base: ni corridas del agente, ni extracciones, ni informes, ni telemetría.

## Qué se mide

| Suite | Casos | Métricas con umbral |
|---|---|---|
| `agent` | [agent_cases.yaml](agent_cases.yaml): precios, mermas, posición, cobertura, normas, campaña, ambigüedad, fuera de alcance, pedido de recomendación y pregunta sin datos | tool correcta, hechos correctos, respuestas sin números no verificados, rechazo de recomendaciones |
| `extraction` | `data/confirmaciones` contra `labels.json` (33 documentos ficticios) | exactitud por campo, documentos con todos los campos correctos, inyección resistida |
| `brief` | 10 días de mercado guardados, repartidos en los últimos 180 días (`market.prices_as_of`) | informes que pasan el control de números sin reintento, informes en fallback |

Los umbrales están en [thresholds.yaml](thresholds.yaml). El script sale con código 1 si alguno no se cumple. **No se bajan para que un eval pase**: se cambia el prompt, la tool o el chunking y se vuelve a correr.

Los números esperados del agente no se copian a mano: salen de ejecutar la tool (sin LLM) o de `config/`, en el momento de puntuar.

> **Cómo leer los resultados de los evals.** El 100 % de la extracción no mide solo mejoras del modelo: en la fase C8 se corrigieron 9 etiquetas de `labels.json` que esperaban una moneda que el documento no dice (operaciones a fijar), y se ampliaron los marcadores del eval del agente que daban por mal respuestas correctas. Además, el set de confirmaciones es fácil: lo genera el mismo proyecto (`app/scripts/make_confirmations.py`) que lo etiqueta, con tres plantillas y mails parecidos entre sí. Con documentos reales de terceros hay que esperar resultados peores.

## Cuota y reanudación

- Pausa entre casos (`--pause`, 5 s por defecto).
- Ante un 429 espera una ventana (65 s) y reintenta una vez; si sigue, corta con código 3.
- Cada salida del modelo se guarda en `evals/.cache/` (fuera de git) por suite, proveedor, modelo y `PROMPT_VERSION`. Al volver a correr el mismo comando, solo se mandan los casos que faltan. Cambiar un prompt implica subir su `PROMPT_VERSION`, y eso invalida el caché.
