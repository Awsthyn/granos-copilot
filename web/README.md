# granos-copilot · web

Front del prototipo (Next.js App Router, TypeScript, Tailwind). UI en español rioplatense para la mesa comercial de una corredora **ficticia**.

| Página | Qué hace |
|--------|----------|
| `/chat` | Asistente: respuesta en streaming (SSE de `POST /agent`), pasos en castellano, fuentes, 👍/👎 con comentario |
| `/informes` | Historial de informes diarios y "Generar el de hoy" (route handler con el token del lado del servidor) |
| `/bandeja` | Revisión de confirmaciones: documento + datos propuestos, evidencia al pasar el mouse, aprobar (Ctrl+Enter) o rechazar |
| `/uso` | Métricas para la reunión de seguimiento con el negocio |

```bash
cp .env.example .env.local
npm install
npm run dev
npm run lint && npm run typecheck && npm test && npm run build
```

Cada página espera a que la API conteste `/health` (Render Free se duerme) y lo avisa. Ver el README del repo y el ADR-013.
