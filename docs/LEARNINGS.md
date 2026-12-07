# Aprendizajes técnicos

Cinco cosas concretas que aprendí armando este prototipo, cada una con el dato que la respalda. Los resultados de evals están en [`evals/RESULTS.md`](../evals/RESULTS.md) y las decisiones en [`DECISIONS.md`](DECISIONS.md).

Todavía no hubo sesiones con usuarios reales (la fase C9 está pendiente): ninguno de estos aprendizajes viene de ahí.

## 1. Los números se verifican después de que el modelo escribe, no se le piden "con cuidado"

El prompt del asistente dice que todo número tiene que salir de una herramienta. Aun así, el código controla cada número de la respuesta contra los resultados de las herramientas: si uno no está, pide una corrección, y si sigue sin estar, lo quita (ADR-011). Con el informe diario pasa lo mismo contra los datos del día; si falla dos veces, sale la plantilla fija.

**El dato:** en la última corrida de evals (2026-12-06 16:40), el 97 % de las respuestas del asistente pasó el control sin reintento: en el 3 % restante, el control encontró un número sin respaldo o una frase de recomendación y pidió corregirla antes de que llegara al usuario. En la primera corrida del mismo día (15:49), el control de recomendaciones tuvo que intervenir en el 25 % de los rechazos ("% de rechazos sin que intervenga el guardrail": 75 %). Al final, el 100 % de las respuestas quedó sin números no verificados.

**Lo que me llevo:** el prompt baja la frecuencia del error; el control es lo que garantiza que no llegue. Hay que medir los dos por separado.

## 2. Las tablas de los PDF no se leen: se cargan a mano, con su fuente y su página

Al extraer el texto de las normas de calidad, las tablas de merma por humedad salen rotas: un valor por línea, sin columnas y sin la fila a la que pertenecen. Un modelo que lee eso puede tomar la merma de otra fila, y la respuesta parece respaldada porque cita la página correcta.

**El dato:** en la carga real, 4 de 213 fragmentos se detectaron como tablas (ADR-010). En vez de pasárselos al modelo, se excluyen de la búsqueda y las mermas las calcula una herramienta que lee `config/mermas_humedad.yaml`, donde cada valor tiene documento, versión y página. En la primera corrida de evals, el caso `norma_manipuleo_trigo` falló: la respuesta no traía la merma por manipuleo de la Norma XX. Se arregló haciendo que la herramienta de mermas también devuelva los valores de la norma cuando no hay humedad ni toneladas, y diciéndole al asistente que esos valores salen de ahí y no de la búsqueda en las normas. En la corrida siguiente, el caso pasó.

**Lo que me llevo:** un número de una tabla regulatoria no va por RAG. RAG sirve para explicar el criterio; el valor sale de un archivo revisado por una persona.

## 3. El modelo no respeta un catálogo si no lo ve escrito, ni sabe en qué año estamos

En la extracción de confirmaciones, el modelo devolvía "venta forward" o "dólares" en lugar de los códigos que espera la base, y las fechas sin año ("el 3/12") las completaba con 2024.

**El dato:** en la primera corrida (2026-12-06 15:49), la exactitud del tipo de operación fue 0 %, la de la moneda 36 % y la de las fechas 76 %; los mails dieron fechas como `2024-12-04` en lugar de `2026-12-04`. Dos cambios: el prompt lista los códigos exactos y el código traduce una palabra a un código solo cuando coincide con uno solo; y el mensaje lleva la fecha de recepción del documento para deducir el año, con la fecha marcada como "confianza media". En la corrida siguiente, tipo de operación y fechas llegaron a 100 %.

**Lo que me llevo:** lo que para una persona es obvio (el año, el nombre de un código) hay que dárselo al modelo. Lo que el modelo deduce se marca para que alguien lo confirme.

## 4. Un eval también se equivoca: antes de cambiar el sistema, revisar la etiqueta

Después de los arreglos del punto 3, la moneda seguía en 73 % y el 73 % de los documentos tenían todo bien, por debajo del umbral de 80 %.

**El dato:** los 9 errores de moneda de la corrida de las 16:26 eran el mismo caso: operaciones a fijar cuyo documento no dice ninguna moneda, y la etiqueta esperaba USD. El modelo devolvía vacío, que es lo correcto según la regla del proyecto ("no lo deduzcas ni lo inventes"). Se corrigió el generador de etiquetas, no el modelo, y la corrida siguiente dio 100 %. Por eso el README avisa que ese 100 % mide en parte etiquetas corregidas, y que el set lo genera y lo etiqueta el mismo proyecto.

**Lo que me llevo:** cuando un eval falla, primero mirar el caso a mano. Bajar el umbral nunca; corregir una etiqueta sí, pero diciéndolo.

## 5. Detrás de un proxy, el servidor no ve a los usuarios

El límite de consultas por IP del asistente protege la cuota gratuita del modelo. En local funcionaba; en Render, no del todo.

**El dato:** en Render, todas las conexiones llegan a la API desde `127.0.0.1`, el proxy de la plataforma (lo muestra el log de accesos del 2026-12-07). Sin otro dato, todos los visitantes compartirían un solo límite de 20 consultas por hora. La solución fue leer la IP de `CF-Connecting-IP`, un header que Cloudflare escribe en cada pedido (ADR-015), y no de `X-Forwarded-For`, cuyo primer valor lo escribe el cliente. Además, la variable que activa esa lectura no estaba cargada en Render (el servicio se creó a mano y no desde el Blueprint), y no había forma de notarlo: se agregó un aviso en el log cuando el header falta. Con la variable cargada, un pedido de prueba pasó por el límite sin aviso.

En el mismo deploy apareció otro problema que los tests no veían: el enmascarado de logs (que tapa CUIT y corta textos largos) rompía cada línea del log de accesos de uvicorn, porque descartaba los datos con los que esa línea se arma. Se vio recién al correr la imagen de Docker.

**Lo que me llevo:** probar la imagen real antes de publicar, y que cada configuración que puede faltar en silencio deje un rastro en el log.
