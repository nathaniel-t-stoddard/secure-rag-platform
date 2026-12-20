"use client";

import clsx from "clsx";
import { type FormEvent, useState } from "react";
import { AnswerMeta } from "@/components/answer/AnswerMeta";
import { AnswerText } from "@/components/answer/AnswerText";
import { SourceDrawer } from "@/components/answer/SourceDrawer";
import { citedNumbers, SourceList } from "@/components/answer/SourceList";
import { Banner } from "@/components/shell/Banner";
import { usePersonas } from "@/components/shell/PersonaSwitcher";
import { Mark } from "@/components/ui/Mark";
import { PageHeader } from "@/components/ui/PageHeader";
import { demoLogin } from "@/lib/auth";
import { applyEvent, newTurn, streamChat, type Turn } from "@/lib/chat";
import { COMPARE_PRESETS } from "@/lib/suggestions";
import type { Persona } from "@/lib/types";

interface Column {
  persona: Persona;
  token: string;
  turn: Turn;
}

const MAX = 4;

export default function ComparePage() {
  const personas = usePersonas();
  const [question, setQuestion] = useState(COMPARE_PRESETS[0]!.question);
  const [chosen, setChosen] = useState<string[]>(COMPARE_PRESETS[0]!.personas);
  const [columns, setColumns] = useState<Column[]>([]);
  const [open, setOpen] = useState<{ chunkId: number; token: string; viewer: string } | null>(null);
  const busy = columns.some((c) => c.turn.status === "retrieving" || c.turn.status === "answering");

  const toggle = (u: string) =>
    setChosen((c) => (c.includes(u) ? c.filter((x) => x !== u) : c.length < MAX ? [...c, u] : c));

  const run = async (q: string, usernames: string[], e?: FormEvent) => {
    e?.preventDefault();
    if (q.trim().length < 3 || usernames.length === 0) return;
    const ordered = (personas.data ?? []).filter((p) => usernames.includes(p.username)).map((p) => p.username);
    const sessions = await Promise.all(ordered.map((u) => demoLogin(u)));
    const cols = sessions.map((s) => ({ persona: s.user, token: s.token, turn: newTurn(q.trim(), s.user.username) }));
    setColumns(cols);
    await Promise.all(
      cols.map(async (col) => {
        const update = (fn: (t: Turn) => Turn) =>
          setColumns((cs) => cs.map((c) => (c.turn.id === col.turn.id ? { ...c, turn: fn(c.turn) } : c)));
        try {
          await streamChat(col.turn.question, (ev) => update((t) => applyEvent(t, ev)), { token: col.token });
        } catch (err) {
          update((t) => ({ ...t, status: "error", error: err instanceof Error ? err.message : "Request failed" }));
        }
      }),
    );
  };

  return (
    <>
      <PageHeader title="Compare access">
        One question, asked by several personas at once. Each answer is built only from the documents that persona may
        open, enforced by row-level security in Postgres. A persona who can't see the answer gets the same reply as when
        no answer exists.
      </PageHeader>

      <form onSubmit={(e) => run(question, chosen, e)} className="mb-3 space-y-3 border border-hair bg-page p-4">
        <div className="flex flex-wrap gap-2">
          <label htmlFor="compare-q" className="sr-only">
            Question
          </label>
          <input
            id="compare-q"
            value={question}
            onChange={(e) => setQuestion(e.target.value)}
            maxLength={1000}
            className="prose-doc min-w-[20rem] flex-1 border border-hair px-3 py-2 text-[16px] outline-none focus:border-ref"
          />
          <button
            type="submit"
            disabled={busy || chosen.length === 0 || question.trim().length < 3}
            className="rounded-sm bg-ink px-4 py-2 text-sm font-semibold text-white disabled:opacity-40"
          >
            Ask {chosen.length} {chosen.length === 1 ? "persona" : "personas"}
          </button>
        </div>
        <fieldset>
          <legend className="mb-1.5 text-sm text-ink-soft">Personas (up to {MAX})</legend>
          <div className="flex flex-wrap gap-2">
            {(personas.data ?? []).map((p) => {
              const on = chosen.includes(p.username);
              return (
                <button
                  key={p.username}
                  type="button"
                  aria-pressed={on}
                  onClick={() => toggle(p.username)}
                  className={clsx(
                    "flex items-center gap-2 rounded-sm border px-2.5 py-1.5 text-sm",
                    on ? "border-ink bg-ground font-semibold" : "border-hair bg-page text-ink-soft hover:text-ink",
                  )}
                >
                  <Mark classification={p.clearance} compartments={[]} />
                  {p.displayName}
                </button>
              );
            })}
          </div>
        </fieldset>
      </form>
      <div className="mb-6 flex flex-wrap items-center gap-x-3 gap-y-1 text-sm">
        <span className="text-ink-soft">Try</span>
        {COMPARE_PRESETS.map((p) => (
          <button
            key={p.question}
            type="button"
            disabled={busy}
            onClick={() => {
              setQuestion(p.question);
              setChosen(p.personas);
              void run(p.question, p.personas);
            }}
            className="text-ref underline decoration-ref/30 underline-offset-4 hover:decoration-ref"
          >
            {p.question}
          </button>
        ))}
      </div>

      {columns.length > 0 && (
        <div
          className="grid gap-4"
          style={{ gridTemplateColumns: `repeat(auto-fit, minmax(${columns.length > 3 ? 260 : 300}px, 1fr))` }}
        >
          {columns.map((c) => (
            <section
              key={c.turn.id}
              aria-label={`Answer for ${c.persona.displayName}`}
              className="border border-hair bg-page"
            >
              <Banner persona={c.persona} />
              <div className="border-b border-hair px-4 py-2.5">
                <h2 className="font-semibold">{c.persona.displayName}</h2>
                <p className="text-xs text-ink-soft">{c.persona.title}</p>
              </div>
              <div className="px-4 py-4">
                {c.turn.status === "error" ? (
                  <p className="text-sm text-restricted">{c.turn.error}</p>
                ) : c.turn.blocks.length === 0 ? (
                  <p className="prose-doc text-ink-soft">Searching…</p>
                ) : (
                  <AnswerText
                    blocks={c.turn.blocks}
                    streaming={c.turn.status === "answering"}
                    onCite={(chunkId) => setOpen({ chunkId, token: c.token, viewer: c.persona.username })}
                  />
                )}
                {c.turn.final && <AnswerMeta final={c.turn.final} showTrace={false} />}
              </div>
              {c.turn.sources.length > 0 && (
                <div className="border-t border-hair">
                  <h3 className="px-4 pt-2.5 text-sm font-semibold text-ink-soft">Sources this persona can open</h3>
                  <SourceList
                    compact
                    sources={c.turn.sources}
                    cited={c.turn.final ? citedNumbers(c.turn.final.blocks) : undefined}
                    onOpen={(chunkId) => setOpen({ chunkId, token: c.token, viewer: c.persona.username })}
                  />
                </div>
              )}
            </section>
          ))}
        </div>
      )}
      <SourceDrawer
        chunkId={open?.chunkId ?? null}
        token={open?.token}
        viewer={open?.viewer}
        onClose={() => setOpen(null)}
      />
    </>
  );
}
