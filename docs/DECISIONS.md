# Registro de decisiones (ADR)

Decisiones de arquitectura cortas. Una entrada por decisión; si una decisión cambia, se agrega una nueva que la reemplaza y se marca la anterior como "Reemplazada por ADR-XXX".

## Plantilla

```markdown
## ADR-XXX: <título>

- **Estado:** Propuesta | Aceptada | Reemplazada por ADR-YYY
- **Fecha:** AAAA-MM-DD

**Contexto:** qué problema hay y qué lo fuerza.
**Opciones:** alternativas consideradas, una línea cada una.
**Decisión:** qué elegimos.
**Trade-off:** qué ganamos y qué resignamos.
**Cuándo revisarla:** la señal concreta que nos haría cambiarla.
```

---

## ADR-001: n8n orquesta P1; la lógica de LLM vive en la API

- **Estado:** Aceptada
- **Fecha:** 2026-12-04

**Contexto:** El informe diario (P1) necesita correr a horario, reintentar si una fuente o la API fallan, entregar por mail y avisar si algo sale mal. También necesita generar texto con un LLM a partir de datos de mercado, y ese texto tiene que ser correcto y evaluable.

**Opciones:**
1. Todo en n8n, incluidos los nodos de LLM y los prompts.
2. Todo en la API, con un scheduler propio (cron en el server o job externo).
3. n8n para orquestar; la API expone un endpoint que obtiene datos, valida, genera y devuelve el informe.

**Decisión:** Opción 3. n8n aporta schedule, reintentos, entrega y rama de error. La API concentra la obtención de datos, la validación de números y la llamada al LLM a través de `app/llm/`.

**Trade-off:** Ganamos lógica testeable con pytest, versionada en git, evaluable con el mismo harness que P2 y P3, e independiente del orquestador. Resignamos la "demo visual" de tener todo en un flujo de n8n y sumamos una dependencia de red (n8n → API dormida en Render Free, que requiere warm-up).

**Cuándo revisarla:** si el orquestador pasa a necesitar lógica de negocio propia (ramas por tipo de cliente, por ejemplo), o si n8n self-hosted resulta inviable para correr todos los días y conviene un scheduler gestionado.

---

## ADR-002: en P2 el LLM no hace cuentas ni SQL libre; usa tools determinísticas

- **Estado:** Aceptada
- **Fecha:** 2026-12-04

**Contexto:** El asistente comercial responde sobre mermas, posición vendida y coberturas. Un número mal calculado o una consulta que devuelve datos de otro productor es un error grave. Los LLM se equivocan en aritmética y un text-to-SQL abierto es difícil de acotar y de autorizar.

**Opciones:**
1. El LLM calcula a partir de los datos que recibe en contexto.
2. Text-to-SQL sobre la base.
3. Tool calling con funciones determinísticas, parámetros validados con Pydantic y acceso a datos filtrado por usuario en la capa de repositorios.

**Decisión:** Opción 3. El LLM elige la tool y sus parámetros; el cálculo y la consulta los hace código testeado. Los valores de dominio (tablas de merma, especificaciones de contratos) salen de `config/` con fuente y página.

**Trade-off:** Ganamos exactitud, trazabilidad (cada número tiene una tool de origen) y control de acceso real. Resignamos flexibilidad: una pregunta que no cubre ninguna tool se responde con "no tengo ese dato" en vez de improvisar, y cada capacidad nueva requiere una tool nueva.

**Cuándo revisarla:** si el eval muestra que una fracción relevante de preguntas reales queda sin cubrir y el patrón es de consultas analíticas ad hoc; ahí evaluar una tool de consulta con SQL restringido (solo lectura, vistas acotadas, por usuario).

---

## ADR-003: en P3 ninguna extracción entra a la base sin revisión humana

- **Estado:** Aceptada
- **Fecha:** 2026-12-04

**Contexto:** Las confirmaciones de venta alimentan entregas, liquidaciones y posición. Un error de carga aparece semanas después y es caro de corregir. La extracción con LLM es buena pero no perfecta, y sus errores suelen ser plausibles.

**Opciones:**
1. Carga automática cuando la confianza supera un umbral.
2. Carga automática con auditoría posterior por muestreo.
3. Toda extracción queda como borrador; una persona aprueba o corrige antes de que se persista como confirmación.

**Decisión:** Opción 3. La extracción produce un borrador validado con reglas determinísticas; Martín aprueba o corrige. Cada corrección se guarda (campo, valor extraído, valor corregido, documento) como señal de calidad para medir y mejorar el extractor.

**Trade-off:** Ganamos seguridad y un dataset de evaluación que crece con el uso. Resignamos parte del ahorro de tiempo: siempre hay un paso humano, y su costo depende de que la UI de revisión sea rápida.

**Cuándo revisarla:** cuando las correcciones acumuladas muestren, para un formato o contraparte puntual, exactitud sostenida en todos los campos críticos durante un período acordado con operaciones; ahí evaluar aprobación automática solo para ese caso, con auditoría por muestreo.
