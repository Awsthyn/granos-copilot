import assert from "node:assert/strict";
import { test } from "node:test";

import { humanStep } from "./steps.ts";

test("names the grain and the producer in plain language", () => {
  // Protects the human-readable progress line; rejects showing raw tool names to users.
  assert.equal(humanStep("get_prices", { grano: "maiz" }), "Consultando precios de maíz…");
  assert.equal(humanStep("calc_merma", { grano: "soja" }), "Calculando merma de soja…");
  assert.equal(
    humanStep("get_position", { productor: "La Lechuza" }),
    "Buscando lo vendido por La Lechuza…",
  );
});

test("falls back to a generic line for unknown tools or missing arguments", () => {
  // Protects against new backend tools; rejects leaking "simulate_v2" or "undefined".
  assert.equal(humanStep("simulate_v2", {}), "Consultando…");
  assert.equal(humanStep("get_prices"), "Consultando precios…");
});
