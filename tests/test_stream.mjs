import test from "node:test";
import assert from "node:assert/strict";
import { readEvents } from "../gep_web/static/stream.mjs";

const collect = async (chunks) => {
  const stream = new ReadableStream({
    start(controller) {
      for (const chunk of chunks) controller.enqueue(chunk);
      controller.close();
    },
  });
  const result = [];
  for await (const event of readEvents(stream)) result.push(event);
  return result;
};
test("fragmented UTF-8 and CRLF preserve the activity and answer", async () => {
  const bytes = new TextEncoder().encode(
    ': heartbeat\r\ndata: {"type":"activity","detail":"搜索森林"}\r\n\r\ndata: {"type":"delta","text":"结果"}\n\n',
  );
  const chunks = Array.from(bytes, (byte) => new Uint8Array([byte]));
  assert.deepEqual(await collect(chunks), [
    { type: "activity", detail: "搜索森林" },
    { type: "delta", text: "结果" },
  ]);
});
test("multiline data and unterminated final event are decoded", async () => {
  const bytes = new TextEncoder().encode('data: {"type":\ndata: "done"}');
  assert.deepEqual(await collect([bytes]), [{ type: "done" }]);
});
test("invalid event raises rather than silently claiming completion", async () => {
  await assert.rejects(
    collect([new TextEncoder().encode("data: bad json\n\n")]),
  );
});
