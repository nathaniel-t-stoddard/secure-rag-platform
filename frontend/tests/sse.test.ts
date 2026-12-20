import { describe, expect, it } from "vitest";
import { parseBlock, readEvents } from "@/lib/sse";

function streamOf(chunks: string[]): ReadableStream<Uint8Array> {
  const enc = new TextEncoder();
  return new ReadableStream({
    start(controller) {
      for (const c of chunks) controller.enqueue(enc.encode(c));
      controller.close();
    },
  });
}

describe("server-sent events", () => {
  it("parses one block", () => {
    expect(parseBlock('event: text\ndata: {"index":0,"text":"Hi"}')).toEqual({
      event: "text",
      data: { index: 0, text: "Hi" },
    });
    expect(parseBlock(": comment only")).toBeNull();
  });

  it("reassembles events split across network chunks", async () => {
    const body = streamOf([
      'event: retrieval\ndata: {"sources":[],"tim',
      'ings":{},"mode":"hybrid_rerank"}\n\nevent: te',
      'xt\ndata: {"index":0,"text":"A"}\n\n',
      'event: final\ndata: {"answerMode":"abstained"}',
    ]);
    const events = [];
    for await (const e of readEvents(body)) events.push(e.event);
    expect(events).toEqual(["retrieval", "text", "final"]);
  });
});
