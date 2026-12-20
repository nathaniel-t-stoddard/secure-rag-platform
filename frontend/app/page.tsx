"use client";

import clsx from "clsx";
import { useEffect, useRef, useState } from "react";
import { AnswerMeta } from "@/components/answer/AnswerMeta";
import { AnswerText } from "@/components/answer/AnswerText";
import { AskBox } from "@/components/answer/AskBox";
import { SourceDrawer } from "@/components/answer/SourceDrawer";
import { citedNumbers, SourceList } from "@/components/answer/SourceList";
import { StageBar } from "@/components/answer/StageBar";
import { useAuth } from "@/lib/auth";
import { applyEvent, newTurn, streamChat, type Turn } from "@/lib/chat";
import { SUGGESTIONS } from "@/lib/suggestions";

export default function AskPage() {
  const { user, username, ready } = useAuth();
  const [turns, setTurns] = useState<Turn[]>([]);
  const [selected, setSelected] = useState<string | null>(null);
  const [open, setOpen] = useState<number | null>(null);
  const [hover, setHover] = useState<number | null>(null);
  const abort = useRef<AbortController | null>(null);
  const endRef = useRef<HTMLDivElement>(null);

  // A conversation belongs to one persona: switching clears it.
  // biome-ignore lint/correctness/useExhaustiveDependencies: reset only when the persona changes
  useEffect(() => {
    abort.current?.abort();
    setTurns([]);
    setSelected(null);
  }, [username]);

  const busy = turns.some((t) => t.status === "retrieving" || t.status === "answering");
  const current = turns.find((t) => t.id === selected) ?? turns.at(-1) ?? null;

  const ask = async (question: string) => {
    const turn = newTurn(question, username);
    setTurns((ts) => [...ts, turn]);
    setSelected(turn.id);
    const controller = new AbortController();
    abort.current = controller;
    const update = (fn: (t: Turn) => Turn) => setTurns((ts) => ts.map((t) => (t.id === turn.id ? fn(t) : t)));
    try {
      await streamChat(question, (e) => update((t) => applyEvent(t, e)), { signal: controller.signal });
    } catch (e) {
      if (controller.signal.aborted) return;
      update((t) => ({ ...t, status: "error", error: e instanceof Error ? e.message : "The request failed" }));
    }
    endRef.current?.scrollIntoView({ behavior: "smooth", block: "end" });
  };

  return (
    <div className="grid gap-6 lg:grid-cols-[minmax(0,1fr)_400px]">
      <section aria-label="Conversation" className="flex min-h-[70vh] flex-col border border-hair bg-page">
        <div className="flex-1 space-y-8 px-6 py-6">
          {turns.length === 0 && (
            <div className="max-w-2xl">
              <h1 className="text-2xl font-bold tracking-tight">
                {user ? `Ask as ${user.displayName.split(" ")[0]}` : "Ask a question"}
              </h1>
              <p className="mt-2 text-ink-soft">
                Answers come only from documents this persona may open: Corvane's policies, standards and contracts, and
                the public NIST SP 800-53 and FAR text. Every statement links to its source. Switch persona at the top
                right to see the same question answered under different access.
              </p>
              <h2 className="mt-6 text-sm font-semibold">Questions to try</h2>
              <ul className="mt-2 space-y-1.5">
                {(SUGGESTIONS[username] ?? []).map((q) => (
                  <li key={q}>
                    <button
                      type="button"
                      disabled={!ready}
                      onClick={() => ask(q)}
                      className="prose-doc text-left text-[16px] text-ref underline decoration-ref/30 underline-offset-4 hover:decoration-ref"
                    >
                      {q}
                    </button>
                  </li>
                ))}
              </ul>
            </div>
          )}
          {turns.map((t) => (
            <article
              key={t.id}
              aria-label={t.question}
              className={clsx("border-l-2 pl-4", t.id === current?.id ? "border-ref" : "border-transparent")}
              onClickCapture={() => setSelected(t.id)}
            >
              <h2 className="mb-2 text-base font-semibold">{t.question}</h2>
              {t.status === "error" ? (
                <p className="text-sm text-restricted" role="alert">
                  {t.error}
                </p>
              ) : t.blocks.length === 0 ? (
                <p className="prose-doc text-ink-soft" aria-live="polite">
                  {t.status === "retrieving"
                    ? "Searching the documents you can open…"
                    : `Reading ${t.sources.length} ${t.sources.length === 1 ? "source" : "sources"}…`}
                </p>
              ) : (
                <AnswerText
                  blocks={t.blocks}
                  streaming={t.status === "answering"}
                  onCite={setOpen}
                  onHover={t.id === current?.id ? setHover : undefined}
                />
              )}
              {t.final && <AnswerMeta final={t.final} />}
            </article>
          ))}
          <div ref={endRef} />
        </div>
        <div className="sticky bottom-0 border-t border-hair bg-page/95 p-3 backdrop-blur">
          <AskBox onAsk={ask} busy={busy || !ready} />
        </div>
      </section>

      <aside aria-label="Sources" className="space-y-4 lg:sticky lg:top-10 lg:self-start">
        <section className="border border-hair bg-page">
          <h2 className="flex items-baseline justify-between border-b border-hair px-4 py-2.5 text-base font-semibold">
            Sources for this answer
            {current && current.sources.length > 0 && (
              <span className="text-xs font-normal text-ink-soft" title="Cross-encoder relevance score">
                relevance
              </span>
            )}
          </h2>
          {current && current.sources.length > 0 ? (
            <SourceList
              sources={current.sources}
              highlighted={hover}
              cited={current.final ? citedNumbers(current.final.blocks) : undefined}
              onOpen={setOpen}
            />
          ) : (
            <p className="px-4 py-4 text-sm text-ink-soft">
              {current && current.status === "done"
                ? "Nothing you can open was relevant enough to answer from."
                : "The passages an answer is built from appear here, each with its marking."}
            </p>
          )}
        </section>
        {current && Object.keys(current.timings).length > 0 && (
          <section className="border border-hair bg-page px-4 py-3">
            <StageBar timings={current.timings} />
          </section>
        )}
      </aside>
      <SourceDrawer chunkId={open} onClose={() => setOpen(null)} />
    </div>
  );
}
