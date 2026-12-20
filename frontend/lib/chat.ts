import { API_URL, ApiError, getToken } from "./api";
import { readEvents } from "./sse";
import type { AnswerBlock, ChatEvent, FinalAnswer, RetrievalMode, Source } from "./types";

export interface Turn {
  id: string;
  question: string;
  persona: string;
  status: "retrieving" | "answering" | "done" | "error";
  sources: Source[];
  timings: Record<string, number>;
  blocks: AnswerBlock[];
  final: FinalAnswer | null;
  error: string | null;
}

export function newTurn(question: string, persona: string): Turn {
  return {
    id: `${Date.now()}-${Math.random().toString(36).slice(2, 8)}`,
    question,
    persona,
    status: "retrieving",
    sources: [],
    timings: {},
    blocks: [],
    final: null,
    error: null,
  };
}

/** Fold one stream event into a turn (pure, so it is easy to test). */
export function applyEvent(turn: Turn, e: ChatEvent): Turn {
  switch (e.event) {
    case "retrieval":
      return { ...turn, status: "answering", sources: e.data.sources, timings: e.data.timings };
    case "text": {
      const blocks = [...turn.blocks];
      const current = blocks[e.data.index] ?? { text: "", citations: [] };
      blocks[e.data.index] = { ...current, text: current.text + e.data.text };
      return { ...turn, blocks };
    }
    case "citation": {
      const blocks = [...turn.blocks];
      const current = blocks[e.data.index] ?? { text: "", citations: [] };
      blocks[e.data.index] = { ...current, citations: [...current.citations, e.data.citation] };
      return { ...turn, blocks };
    }
    case "final":
      return { ...turn, status: "done", blocks: e.data.blocks, final: e.data };
    case "error":
      return { ...turn, status: "error", error: e.data.message };
  }
}

export async function streamChat(
  question: string,
  onEvent: (e: ChatEvent) => void,
  opts: { token?: string | null; mode?: RetrievalMode; signal?: AbortSignal } = {},
): Promise<void> {
  const token = opts.token === undefined ? getToken() : opts.token;
  const res = await fetch(`${API_URL}/api/v1/chat`, {
    method: "POST",
    headers: { "Content-Type": "application/json", ...(token ? { Authorization: `Bearer ${token}` } : {}) },
    body: JSON.stringify({ question, mode: opts.mode ?? "hybrid_rerank" }),
    signal: opts.signal,
  });
  if (!res.ok || !res.body) {
    const text = await res.text();
    const body = text ? (JSON.parse(text) as { detail?: string }) : null;
    throw new ApiError(res.status, body?.detail ?? res.statusText, body);
  }
  for await (const event of readEvents(res.body)) onEvent(event);
}
