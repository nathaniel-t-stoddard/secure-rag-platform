import { describe, expect, it } from "vitest";
import { applyEvent, newTurn } from "@/lib/chat";
import type { Citation, FinalAnswer } from "@/lib/types";

const cite: Citation = { type: "search_result_location", n: 1, chunkId: 7, documentTitle: "Auth", locator: "Lockout" };

describe("applyEvent", () => {
  it("folds a streamed answer into a turn", () => {
    let t = newTurn("How long is the lockout?", "engineer");
    t = applyEvent(t, { event: "retrieval", data: { sources: [], timings: { total: 300 }, mode: "hybrid_rerank" } });
    expect(t.status).toBe("answering");
    t = applyEvent(t, { event: "text", data: { index: 0, text: "Accounts lock " } });
    t = applyEvent(t, { event: "text", data: { index: 0, text: "after 10 attempts." } });
    t = applyEvent(t, { event: "citation", data: { index: 0, citation: cite } });
    expect(t.blocks).toEqual([{ text: "Accounts lock after 10 attempts.", citations: [cite] }]);
    const final = { answerMode: "model", blocks: [{ text: "Final.", citations: [] }] } as unknown as FinalAnswer;
    t = applyEvent(t, { event: "final", data: final });
    expect(t.status).toBe("done");
    expect(t.blocks[0]?.text).toBe("Final.");
  });

  it("records in-band errors", () => {
    const t = applyEvent(newTurn("q?", "hr"), {
      event: "error",
      data: { message: "The answer could not be completed." },
    });
    expect(t.status).toBe("error");
    expect(t.error).toMatch(/could not be completed/);
  });
});
