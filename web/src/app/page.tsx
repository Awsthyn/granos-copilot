import { ApiStatus } from "./api-status";

export default function Home() {
  return (
    <main>
      <h1>granos-copilot</h1>
      <p className="lead">
        Copiloto con IA para la mesa comercial de una corredora de granos ficticia.
      </p>

      <section aria-labelledby="estado">
        <h2 id="estado">Estado de la API</h2>
        <ApiStatus />
      </section>

      <p className="notice">
        Prototipo sobre una empresa ficticia: la corredora, las personas y los documentos son
        inventados. Nada de lo que muestra es una recomendación de inversión.
      </p>
    </main>
  );
}
