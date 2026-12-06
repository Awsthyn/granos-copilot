import assert from "node:assert/strict";
import { test } from "node:test";

import { parseSse, readSse } from "./sse.ts";

test("parses complete events and keeps the incomplete tail", () => {
  // Protects streaming of /agent; rejects losing an event split across network chunks.
  const { events, rest } = parseSse(
    'event: step\ndata: {"paso":1}\n\nevent: token\ndata: {"texto":"Ho',
  );

  assert.deepEqual(events, [{ event: "step", data: { paso: 1 } }]);
  assert.equal(rest, 'event: token\ndata: {"texto":"Ho');
});

test("handles CRLF, comments and data without a space", () => {
  // Protects robustness against proxies; rejects dropping events framed with \r\n.
  const { events } = parseSse(': ping\r\nevent: done\r\ndata:{"cached":true}\r\n\r\n');

  assert.deepEqual(events, [{ event: "done", data: { cached: true } }]);
});

test("reads a stream chunked in the middle of a multibyte character", async () => {
  // Protects accented answers; rejects garbling "maíz" when a chunk splits its bytes.
  const bytes = new TextEncoder().encode('event: token\ndata: {"texto":"maíz"}\n\n');
  const cut = bytes.indexOf(0xc3) + 1; // inside the two bytes of "í"
  const body = new ReadableStream<Uint8Array>({
    start(controller) {
      controller.enqueue(bytes.slice(0, cut));
      controller.enqueue(bytes.slice(cut));
      controller.close();
    },
  });

  const events = [];
  for await (const event of readSse(body)) events.push(event);

  assert.deepEqual(events, [{ event: "token", data: { texto: "maíz" } }]);
});
