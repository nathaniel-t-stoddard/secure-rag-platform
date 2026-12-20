"use client";

import { useQuery } from "@tanstack/react-query";
import clsx from "clsx";
import Link from "next/link";
import { useParams } from "next/navigation";
import { useState } from "react";
import { AnswerText } from "@/components/answer/AnswerText";
import { SourceDrawer } from "@/components/answer/SourceDrawer";
import { StageBar } from "@/components/answer/StageBar";
import { Mark } from "@/components/ui/Mark";
import { Panel } from "@/components/ui/PageHeader";
import { ErrorState, Loading } from "@/components/ui/States";
import { ApiError, api } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import { ms, usd, when } from "@/lib/format";
import type { TraceDetail } from "@/lib/types";

export default function TracePage() {
  const { id } = useParams<{ id: string }>();
  const { username, ready } = useAuth();
  const [open, setOpen] = useState<number | null>(null);
  const trace = useQuery({
    queryKey: ["trace", username, id],
    queryFn: () => api<TraceDetail>(`/api/v1/traces/${id}`),
    enabled: ready,
    retry: false,
  });
  if (trace.isLoading || !ready) return <Loading />;
  if (trace.error instanceof ApiError && trace.error.status === 404)
    return (
      <div className="max-w-xl border border-hair bg-page p-6">
        <h1 className="text-xl font-bold">Trace not found</h1>
        <p className="mt-2 text-ink-soft">It doesn't exist, or this persona isn't allowed to see it.</p>
        <Link href="/activity" className="mt-4 inline-block text-ref underline underline-offset-2">
          Back to activity
        </Link>
      </div>
    );
  if (trace.isError) return <ErrorState error={trace.error} />;
  const t = trace.data!;
  const p = t.payload;
  const used = new Set(p.context);
  return (
    <div className="space-y-6">
      <div>
        <Link href="/activity" className="text-sm text-ref underline underline-offset-2">
          Activity
        </Link>
        <h1 className="mt-1 text-2xl font-bold tracking-tight">{t.question}</h1>
        <p className="mt-1 text-sm text-ink-soft">
          Asked by {t.username}, {when(t.createdAt)}. Retrieval: {t.mode.replace("_", " + ")}. Total {ms(t.totalMs)},{" "}
          {usd(t.costUsd)}.
        </p>
      </div>
      <div className="grid gap-6 lg:grid-cols-[minmax(0,1fr)_360px]">
        <Panel title="Answer">
          <div className="px-5 py-4">
            <AnswerText blocks={p.blocks} onCite={setOpen} />
          </div>
        </Panel>
        <div className="space-y-4">
          <Panel title="How it was produced">
            <dl className="grid grid-cols-[auto_1fr] gap-x-4 gap-y-1.5 px-4 py-3 text-sm">
              <dt className="text-ink-soft">Mode</dt>
              <dd>
                {p.answerMode === "model"
                  ? `${p.model ?? "Claude"}${p.replayed ? ", replayed" : ""}`
                  : p.answerMode === "extractive"
                    ? "Quoted from sources (no model call)"
                    : "No answer"}
              </dd>
              <dt className="text-ink-soft">Grounding</dt>
              <dd>
                {p.grounding
                  ? `${p.grounding.citedClaims} of ${p.grounding.claims} statements cited${p.grounding.grounded ? "" : ", not grounded"}`
                  : "-"}
              </dd>
              <dt className="text-ink-soft">Instructions removed</dt>
              <dd>{p.injectionRemoved}</dd>
              <dt className="text-ink-soft">Tokens</dt>
              <dd>{p.usage.input_tokens ? `${p.usage.input_tokens} in, ${p.usage.output_tokens ?? 0} out` : "None"}</dd>
              <dt className="text-ink-soft">Recorded cost</dt>
              <dd>{usd(p.recordedCostUsd)}</dd>
            </dl>
          </Panel>
          <Panel>
            <div className="px-4 py-3">
              <StageBar timings={p.timings as Record<string, number>} />
            </div>
          </Panel>
        </div>
      </div>
      <Panel title={`Retrieved candidates (${p.candidates.length})`}>
        <p className="px-4 pt-3 text-sm text-ink-soft">
          Ranks from vector search and keyword search, fused by reciprocal rank, then rescored by the cross-encoder.
          Highlighted rows were passed to the answer step.
        </p>
        <div className="overflow-x-auto">
          <table className="table-ruled mt-2 w-full text-sm">
            <thead>
              <tr>
                <th scope="col">Marking</th>
                <th scope="col">Passage</th>
                <th scope="col" className="text-right">
                  Vector rank
                </th>
                <th scope="col" className="text-right">
                  Keyword rank
                </th>
                <th scope="col" className="text-right">
                  Fused
                </th>
                <th scope="col" className="text-right">
                  Rerank
                </th>
              </tr>
            </thead>
            <tbody>
              {p.candidates.map((c) => (
                <tr key={c.chunkId} className={clsx(used.has(c.chunkId) && "bg-ref-wash/60")}>
                  <td>
                    <Mark classification={c.classification} compartments={c.departments} />
                  </td>
                  <td>
                    <button
                      type="button"
                      onClick={() => setOpen(c.chunkId)}
                      className="text-left hover:text-ref hover:underline"
                    >
                      <span className="font-semibold">{c.documentTitle}</span>
                      <span className="block text-xs text-ink-soft">{c.locator}</span>
                    </button>
                  </td>
                  <td className="text-right">{c.denseRank ?? "-"}</td>
                  <td className="text-right">{c.keywordRank ?? "-"}</td>
                  <td className="text-right">{c.fused.toFixed(4)}</td>
                  <td className="text-right">{c.rerankScore?.toFixed(2) ?? "-"}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </Panel>
      <SourceDrawer chunkId={open} onClose={() => setOpen(null)} />
    </div>
  );
}
