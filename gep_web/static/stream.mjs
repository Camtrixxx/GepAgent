// SSE decoding shared by the browser and dependency-free Node tests.
export async function* readEvents(body) {
  const reader = body.getReader();
  const decoder = new TextDecoder();
  let buffer = "",
    data = [];
  const take = (line) => {
    if (line === "") {
      if (!data.length) return null;
      const raw = data.join("\n");
      data = [];
      return raw === "[DONE]" ? { type: "done" } : JSON.parse(raw);
    }
    if (line.startsWith("data:")) data.push(line.slice(5).replace(/^ /, ""));
    return null;
  };
  try {
    for (;;) {
      const { value, done } = await reader.read();
      buffer += decoder.decode(value, { stream: !done });
      let newline;
      while ((newline = buffer.indexOf("\n")) >= 0) {
        const event = take(buffer.slice(0, newline).replace(/\r$/, ""));
        buffer = buffer.slice(newline + 1);
        if (event) yield event;
      }
      if (done) {
        if (buffer) take(buffer.replace(/\r$/, ""));
        const event = take("");
        if (event) yield event;
        break;
      }
    }
  } finally {
    await reader.cancel().catch(() => {});
    reader.releaseLock();
  }
}
