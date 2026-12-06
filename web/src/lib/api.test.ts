import assert from "node:assert/strict";
import { test } from "node:test";

import { errorFor } from "./api.ts";

test("tells an exhausted Gemini quota apart from the per-IP limit", () => {
  // Protects the quota message; rejects telling users to slow down when the quota ran out.
  const quota = errorFor(429, "se agotó la cuota del proveedor de IA; probá en unos minutos");
  const limit = errorFor(429, "demasiadas consultas; probá más tarde");

  assert.equal(quota.kind, "quota");
  assert.match(quota.message, /cuota gratuita de Gemini/);
  assert.equal(limit.kind, "rate_limit");
});

test("shows FastAPI validation messages instead of a generic error", () => {
  // Protects review feedback; rejects hiding why an approval was refused.
  const error = errorFor(422, [{ msg: "precio es obligatorio salvo en operaciones a fijar" }]);

  assert.equal(error.kind, "invalid");
  assert.equal(error.message, "precio es obligatorio salvo en operaciones a fijar");
});
