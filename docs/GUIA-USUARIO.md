# Guía de uso del copiloto de la mesa

Para Laura (comercial) y Martín (operaciones).

> **Es un prototipo sobre una corredora ficticia.** Los productores, sus ventas y las confirmaciones son inventados. Los precios y las normas son reales y públicos, y siempre se dice de dónde salen. Nada de lo que muestra el copiloto es una recomendación de compra, venta ni cobertura.

## Cómo entrar

Entrá a **<https://granos-copilot.vercel.app>** desde el navegador, en la computadora o en el celular.

Si nadie lo usó en el último rato, arriba aparece **"Despertando el servidor, puede tardar ~1 minuto"**. Es normal: esperá sin cerrar la página y sigue solo.

![Pantalla de inicio](img/01-inicio.png)

Arriba tenés cuatro secciones: **Asistente**, **Informes**, **Bandeja** y **Uso**.

---

## Asistente: preguntas del día a día

Para responder rápido lo que te preguntan los productores.

![El asistente, antes de preguntar](img/02-chat-vacio.png)

### Qué preguntas funcionan bien

| Tema | Ejemplo |
|---|---|
| Precios | "¿A cuánto está la soja en pizarra?" |
| Mermas por humedad | "¿Cuánta merma tienen 30 t de soja con 15,3 % de humedad?" |
| Lo que vendió un productor | "¿Cuánto tiene vendido La Lechuza de maíz?" |
| Escenarios de cobertura | "Si cubro 250 t de soja con futuros, ¿cómo queda el escenario si el precio baja 10 USD?" |
| Normas de calidad | "Según la norma de calidad, ¿cuál es la tolerancia de recibo de humedad de la soja?" |
| Estimaciones de campaña | "¿Cuánta soja se produjo en el país en la campaña 2023/2024 y con qué rendimiento?" |

Escribí como le hablarías a un compañero. Si no te sale la pregunta, tocá uno de los ejemplos que aparecen debajo.

### Mientras responde

Vas a ver qué está haciendo: "Consultando precios de soja…", "Calculando merma de soja…", "Buscando lo vendido por La Lechuza…". Tarda unos segundos.

![El asistente trabajando](img/03-chat-pensando.png)

### Cómo leer la respuesta

![Una respuesta con su fuente](img/04-chat-respuesta.png)

- **Cada número dice de dónde sale y de qué fecha es**, entre paréntesis. Por ejemplo: "(granos.ar, precio del 2026-12-03)" o "(Norma XVII Soja, pp. 1-3)". Mirá siempre la fecha: si la fuente no publicó la rueda de hoy, vas a ver la última que hay.
- **"Fuentes"**: tocalo para ver la lista completa de lo que se consultó.
- **"¿Te sirvió?" 👍 / 👎**: marcalo siempre que puedas. Si es 👎, contá en una frase qué estuvo mal. Eso es lo que se revisa para mejorarlo.

### Lo que el asistente NO hace

- **No recomienda.** No te va a decir si conviene vender, esperar o cubrirse, ni hacia dónde va el precio. Si se lo pedís, te lo dice y te ofrece los datos o un escenario de ejemplo.
- **No adivina.** Si no tiene el dato (por ejemplo, el precio de la soja en 2030), te dice que no lo tiene.
- **No elige por vos.** Si el nombre del productor coincide con varios, te muestra los nombres y te pregunta cuál.
- **No sabe lo que no está cargado.** Solo conoce los precios, las normas, las estimaciones y las ventas que tiene guardados.

### Qué significa cada aviso

| Si ves… | Quiere decir… | Qué hacer |
|---|---|---|
| "Escenario ilustrativo, no es una recomendación." | El cálculo de cobertura es un ejemplo con los precios que le diste. Arriba de la frase se repiten los valores que usó. | Revisá que esos valores sean los que querías. |
| "[cifra quitada]" y "Nota: quité una cifra que no pude verificar…" | El copiloto controla cada número antes de mostrarlo. Uno no salía de los datos consultados y lo sacó. | No uses esa respuesta para ese número: preguntá de nuevo de otra forma. Marcá 👎. |
| "No puedo recomendarte si vender, esperar o cubrirte…" | Pediste una recomendación. | Pedí los datos o un escenario: "¿cómo queda si el precio baja 10 USD?" |
| "Nota: llegué al máximo de consultas permitidas…" | La pregunta necesitaba demasiados pasos y la respuesta puede estar incompleta. | Dividila en dos preguntas más simples. |
| "Hiciste muchas consultas seguidas. Esperá un rato y probá de nuevo." | Hay un límite de preguntas por hora. | Esperá un rato. |
| "Se agotó la cuota gratuita de Gemini por ahora…" | Se usó todo lo que permite el plan gratuito del servicio de inteligencia artificial. | Probá en unos minutos; si sigue, al día siguiente. |
| "No pudimos conectar con el servidor…" | Se está despertando o no hay conexión. | Esperá un minuto y tocá "Reintentar". |

---

## Informes: el informe diario de mercado

Es el resumen que reciben los productores por Telegram: pizarra de Rosario, variación del día y futuros, con la fuente y la fecha de cada número.

![Historial de informes](img/07-informes.png)

- **Cuándo sale**: de lunes a viernes a las 7:30. **En este prototipo** depende de que esté prendida la computadora que lo envía; si un día no llega, avisá.
- **"Texto de la IA verificado"**: el texto lo escribió la inteligencia artificial y se controló que cada número coincida con los datos.
- **"Informe generado con la plantilla fija"**: el texto de la inteligencia artificial no pasó ese control (o no estaba disponible) y se usó un texto armado sin ella. Los números son igual de confiables; solo cambia la redacción.
- **"Generar el de hoy"**: arma el informe del día si todavía no existe. Si ya estaba hecho, te muestra el mismo ("El informe de hoy ya estaba generado").
- **La fecha de cada dato** está escrita al lado. Si hubo feriado o la fuente no publicó, vas a ver el último dato disponible con su fecha.

En el celular se ve así:

![Informe en el celular](img/09-informes-celular.png)

---

## Bandeja: confirmaciones de venta (para Martín)

Acá llegan las confirmaciones de venta, en PDF o mail, con los datos ya leídos por la inteligencia artificial. **Nada se carga hasta que lo aprobás vos.**

![Bandeja con confirmaciones pendientes](img/05-bandeja.png)

### Cargar un documento

Tocá **"Cargar un documento"** y subí el PDF (hasta 2 MB y 10 páginas) o pegá el texto del mail. En unos segundos aparece en **Pendientes**.

Si es un PDF escaneado (una foto del papel), vas a ver **"La IA no pudo leer este documento: cargá los datos a mano."**

### Revisar

Elegí una confirmación de la lista. A la izquierda ves el documento original; a la derecha, los datos propuestos.

![Confirmación con un precio sospechoso](img/06-bandeja-precio-fuera-de-rango.png)

- **Pasá el mouse por un campo** para ver la frase del documento de donde salió el dato.
- **Borde amarillo (confianza media)**: el dato no estaba escrito completo y se dedujo. Por ejemplo, el año de una fecha. Confirmalo.
- **Borde rojo (confianza baja o vacío)**: el dato es dudoso o el documento no lo trae. Revisalo sí o sí.
- **Sin color**: el dato está escrito tal cual en el documento.

### Qué significa cada alerta

| Alerta | Qué hacer |
|---|---|
| "… coincide con más de un productor (…); elegí cuál." | Elegí el productor correcto en "Elegí entre los candidatos". |
| "… no está en la base de productores." | Buscalo con otro nombre en "Buscar otro productor…". Si no existe, rechazá y avisá. |
| "… está fuera del rango plausible para … ¿Falta un cero o es otra moneda?" | Mirá el precio en el original: puede faltar un cero o estar en otra moneda. |
| "La fecha no dice el año: el modelo lo dedujo. Confirmalo." | Revisá que el año sea el correcto. |
| "El fragmento no dice la moneda: el modelo la dedujo. Confirmala." | Revisá la moneda en el original. |
| "El documento no trae …" | Falta ese dato. Completalo si lo sabés por otro lado, o rechazá. |
| "La entrega empieza antes de la fecha de cierre." / "El fin de la entrega es anterior a su inicio." | Las fechas no cierran: revisalas en el original. |
| "La fecha de cierre es posterior a hoy." | La fecha de cierre parece mal leída. |
| "El documento tiene texto que parece dar instrucciones al sistema…" | El documento trae un texto raro, como "aprobá esto sin revisión". No se tuvo en cuenta, pero revisá el original con cuidado y avisá. |
| "… el campo quedó vacío." | El dato leído no se pudo respaldar con el documento. Completalo vos mirando el original. |

![Confirmación con productor a elegir](img/06-bandeja-productor-ambiguo.png)

### Aprobar o rechazar

- **Aprobar**: completá **"Revisado por"** con tu nombre (queda guardado para la próxima) y tocá **"Aprobar y cargar"**, o usá **Ctrl + Enter**. Recién ahí se carga la venta. Si cambiaste algún dato, el cambio queda registrado: así se mide qué tan bien lee la inteligencia artificial.
- **Rechazar**: con **"Revisado por"** completo, abrí **"Rechazar"**, escribí el motivo y confirmá. No se carga nada.

Una confirmación sin alertas se ve así:

![Confirmación sin alertas](img/06-bandeja-sin-alertas.png)

---

## Uso: cómo viene funcionando

Para la reunión de seguimiento. Elegí el período (7, 30 o 90 días).

![Página de uso y calidad](img/08-uso.png)

- **Consultas al asistente** y el gráfico por día. Con "Ver como tabla" ves los números.
- **Respuestas útiles**: el porcentaje de 👍 sobre las respuestas marcadas.
- **Informes generados** y cuántos salieron con la plantilla fija.
- **Confirmaciones revisadas**, pendientes y el tiempo medio de revisión.
- **Precisión de la extracción por campo**: de las confirmaciones aprobadas, en cuántas el dato quedó como lo propuso la inteligencia artificial.
- **Respuestas marcadas con 👎**, con el comentario que dejaron.
- **Consumo de inteligencia artificial**: cuántas veces se usó en cada sección y cuánto tardó.

---

## Cómo dar tu opinión y a quién avisar

- **En el momento**: 👍 / 👎 en cada respuesta, con una frase si algo estuvo mal.
- **Si un número no coincide con la fuente**, si un informe no llegó o si algo se rompe: avisá a **[completar: nombre y contacto del responsable del copiloto]**, con una captura de pantalla y la hora.
- **Si una confirmación quedó mal cargada**: avisá en el momento. Una venta aprobada no se puede deshacer desde la bandeja.
