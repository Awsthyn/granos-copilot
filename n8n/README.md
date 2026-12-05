# n8n: informe diario (P1)

Workflow que todos los días hábiles a las 7:30 (hora de Buenos Aires) le pide el informe a la API y lo manda por Telegram. Archivo: [`informe-diario.json`](informe-diario.json). Se probó la importación en n8n 3.4.4.

## Por qué la lógica de LLM está en la API y no en n8n

Ver [ADR-001](../docs/DECISIONS.md). n8n solo orquesta: horario, reintentos, entrega y avisos de error. La API arma el snapshot de precios, llama al LLM, verifica que cada número del texto salga de los datos (y si no, usa una plantilla sin LLM) y guarda el informe. Así esa lógica tiene tests, queda versionada en git y no depende del orquestador.

## Qué hace cada nodo

| Nodo | Qué hace |
|------|----------|
| **Lunes a viernes 7:30** | Schedule Trigger con cron `30 7 * * 1-5`. La zona horaria del workflow es `America/Argentina/Buenos_Aires`. Los feriados no se saltean (no hay calendario de feriados todavía). |
| **Probar a mano** | Manual Trigger para correrlo desde el editor. |
| **Configuración** | Valores que no son secretos: URL de la API y chat ids del informe y del operador. Se editan después de importar. |
| **Despertar API** | `GET /health` con 90 s de timeout y 3 intentos: Render Free duerme el servicio y el primer pedido puede tardar. |
| **Pedir informe** | `GET /brief/daily` con el token desde una credencial de n8n, 90 s de timeout y 3 intentos. Si la API ya generó el informe del día, lo devuelve sin volver a llamar al LLM. |
| **Enviar informe** | Telegram, `parse_mode = MarkdownV2`. La API ya manda el texto escapado (`texto_telegram`). |
| **¿Informe de respaldo?** | IF sobre `fallback`. El informe se envía igual. |
| **Avisar respaldo al operador** | Si `fallback = true`, avisa al operador con el motivo: el LLM falló dos veces la verificación o se agotó la cuota. |
| **Avisar error al operador** | Salida de error de "Despertar API" y de "Pedir informe": la API no respondió después de los reintentos. |
| **Error en el workflow** + **Avisar falla al operador** | Error Trigger para cualquier otra falla (p. ej. Telegram rechazó el mensaje). Solo corre si este workflow está elegido como *Error workflow* en sus propios settings (paso 5). |

## Cómo importarlo

1. Levantá n8n (local, Docker) y abrí el editor.
2. **Workflows → Import from File** y elegí `n8n/informe-diario.json`.
3. Creá las dos credenciales (ver abajo) y asignalas:
   - **Pedir informe** → *Authentication: Generic Credential Type → Header Auth* → la credencial de la API.
   - Los cuatro nodos de Telegram → la credencial del bot.
4. Editá el nodo **Configuración**: `API_BASE_URL` (sin `/` final; para la API local desde n8n en Docker, `http://host.docker.internal:8000`), `TELEGRAM_CHAT_ID` y `OPERATOR_CHAT_ID`. Editá también el chat id de **Avisar falla al operador**, que corre fuera del flujo principal y no lee "Configuración".
5. En **Settings** del workflow, elegí este mismo workflow como **Error workflow** y guardá.
6. Probalo con **Probar a mano**. Cuando funcione, activalo con el switch *Active*.

## Credenciales a crear en la UI de n8n

| Credencial | Tipo | Campos |
|------------|------|--------|
| `granos-copilot API` | **Header Auth** | *Name:* `Authorization` · *Value:* `Bearer <BRIEF_API_TOKEN>` (el mismo valor que la API tiene en su entorno) |
| `granos-copilot Telegram` | **Telegram API** | *Access Token:* el token de @BotFather (`TELEGRAM_BOT_TOKEN`) |

Las credenciales quedan en la base de n8n, cifradas. **Nunca** se exportan en este JSON: si volvés a exportar el workflow, revisá que no tenga tokens ni chat ids reales. El test `tests/test_n8n_workflow.py` lo verifica sobre el archivo versionado.

## Limitaciones

- n8n corre en una máquina local: si está apagada a las 7:30, no hay informe (documentado en el discovery de P1).
- Los feriados no se detectan: el informe sale igual y la API marca el dato como viejo si no hubo rueda.
- El informe usa los precios cargados en la base. La carga diaria (`python -m app.ingest pizarra` + `precios` y `futuros-a3`) todavía se corre a mano; si no se corrió, el informe avisa que el dato es viejo.
