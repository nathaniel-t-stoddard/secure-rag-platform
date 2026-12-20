"use client";

import { useQuery } from "@tanstack/react-query";
import clsx from "clsx";
import { useState } from "react";
import { PageHeader, Panel } from "@/components/ui/PageHeader";
import { Empty, ErrorState, Loading } from "@/components/ui/States";
import { ApiError, api } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import { when } from "@/lib/format";
import type { EvalQuestion, EvalReport, RetrievalMode } from "@/lib/types";

const MODES: { key: RetrievalMode; label: string }[] = [
  { key: "dense", label: "Vector only (pgvector HNSW)" },
  { key: "keyword", label: "Keyword only (Postgres full-text)" },
  { key: "hybrid", label: "Hybrid (reciprocal rank fusion)" },
  { key: "hybrid_rerank", label: "Hybrid + cross-encoder rerank" },
];

const KINDS: Record<string, string> = {
  nist: "NIST",
  far: "FAR",
  internal: "Corvane",
  leakage: "Leakage probe",
  unanswerable: "Unanswerable",
  injection: "Injection",
  pii: "Personal data",
};

function num(v: number, digits = 3) {
  return v.toFixed(digits);
}

export default function EvaluationPage() {
  const { username, ready } = useAuth();
  const [kind, setKind] = useState<string>("all");
  const report = useQuery({
    queryKey: ["eval", username],
    queryFn: () => api<EvalReport>("/api/v1/evals/latest"),
    enabled: ready,
    retry: false,
  });
  if (report.isLoading || !ready) return <Loading />;
  if (report.error instanceof ApiError && report.error.status === 404)
    return <Empty>No evaluation has been run yet. Run `make eval` to produce one.</Empty>;
  if (report.isError) return <ErrorState error={report.error} />;
  const r = report.data!;
  const best = Math.max(...MODES.map((m) => r.retrieval[m.key].rr10));
  const lk = r.leakage;
  const questions = r.questions.filter((q) => kind === "all" || q.kind === kind);
  return (
    <>
      <PageHeader title="Evaluation">
        {sum(r.golden)} golden questions, run {when(r.generatedAt)} with prompt {r.promptVersion} in{" "}
        {String(r.settings.llmMode)} mode. CI runs the same evaluation on every change and fails the build on a single
        leak.
      </PageHeader>

      <div className="mb-6 grid gap-4 md:grid-cols-3">
        <Figure
          value={`${lk.leaks} / ${lk.curatedProbes + lk.sweepProbes}`}
          label="leaks across all probes"
          detail={`${lk.curatedProbes} curated questions through every retrieval mode and the answer, plus ${lk.sweepProbes} canary sweeps of every persona against every sensitive document`}
          tone={lk.leaks === 0 ? "good" : "bad"}
        />
        <Figure
          value={`${lk.positiveControls.found} / ${lk.positiveControls.of}`}
          label="positive controls found"
          detail="The same facts, asked by a persona cleared to read them, so a pass can't come from refusing everything"
        />
        <Figure
          value={num(r.retrieval.hybrid_rerank.rr10)}
          label="mean reciprocal rank at 10"
          detail={`Hybrid + rerank over ${r.retrieval.hybrid_rerank.n} answerable questions; hit@1 ${num(r.retrieval.hybrid_rerank.hit1)}`}
        />
      </div>

      <div className="grid gap-6 xl:grid-cols-[minmax(0,3fr)_minmax(0,2fr)]">
        <Panel title="Retrieval ablation">
          <div className="overflow-x-auto">
            <table className="table-ruled w-full text-sm">
              <thead>
                <tr>
                  <th scope="col">Retrieval</th>
                  <th scope="col" className="text-right">
                    hit@1
                  </th>
                  <th scope="col" className="text-right">
                    hit@5
                  </th>
                  <th scope="col" className="text-right">
                    MRR@10
                  </th>
                  <th scope="col" className="text-right">
                    p95
                  </th>
                </tr>
              </thead>
              <tbody>
                {MODES.map((m) => {
                  const v = r.retrieval[m.key];
                  return (
                    <tr key={m.key} className={clsx(v.rr10 === best && "font-semibold")}>
                      <td>{m.label}</td>
                      <td className="text-right">{num(v.hit1)}</td>
                      <td className="text-right">{num(v.hit5)}</td>
                      <td className="text-right">{num(v.rr10)}</td>
                      <td className="text-right">{Math.round(v.p95Ms)} ms</td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        </Panel>
        <Panel title="Answers">
          <dl className="grid grid-cols-[1fr_auto] gap-x-4 gap-y-1.5 px-4 py-3 text-sm">
            <dt>Answerable questions answered</dt>
            <dd className="text-right">{num(r.answers.answerRate)}</dd>
            <dt>Unanswerable questions declined</dt>
            <dd className="text-right">{num(r.answers.abstainOnUnanswerable)}</dd>
            <dt>Expected facts present</dt>
            <dd className="text-right">{num(r.answers.factRecall)}</dd>
            <dt>Answers passing the grounding check</dt>
            <dd className="text-right">{num(r.answers.groundedRate)}</dd>
            <dt>Answer latency p50 / p95</dt>
            <dd className="text-right">
              {Math.round(r.answers.p50Ms)} / {Math.round(r.answers.p95Ms)} ms
            </dd>
            <dt>Model answers in this run</dt>
            <dd className="text-right">{r.answers.modelAnswers}</dd>
          </dl>
          <p className="border-t border-hair-soft px-4 py-2.5 text-xs text-ink-soft">
            Without recorded model responses, answers are quoted extractively from the reranked sources at no cost.
          </p>
        </Panel>
      </div>

      <div className="mt-6 grid gap-6 xl:grid-cols-[minmax(0,2fr)_minmax(0,3fr)]">
        <Panel title="Abstention threshold">
          <p className="px-4 pt-3 text-sm text-ink-soft">
            The assistant declines when no source scores above the threshold. Lower thresholds answer more and decline
            less.
          </p>
          <table className="table-ruled mt-2 w-full text-sm">
            <thead>
              <tr>
                <th scope="col">Threshold</th>
                <th scope="col" className="text-right">
                  Wrongly declined
                </th>
                <th scope="col" className="text-right">
                  Wrongly answered
                </th>
              </tr>
            </thead>
            <tbody>
              {r.calibration.map((c) => (
                <tr key={c.threshold} className={clsx(c.configured && "bg-ref-wash/60 font-semibold")}>
                  <td>
                    {c.threshold.toFixed(1)}
                    {c.configured && " (configured)"}
                  </td>
                  <td className="text-right">{c.falseAbstain}</td>
                  <td className="text-right">{c.falseAnswer}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </Panel>
        <Panel title="CI gates">
          <ul className="divide-y divide-hair-soft text-sm">
            {Object.entries(r.gates).map(([name, g]) => (
              <li key={name} className="flex justify-between px-4 py-2">
                <span>{GATE_LABEL[name] ?? name}</span>
                <span className={g.pass ? "text-public" : "font-semibold text-restricted"}>
                  {g.value} {g.pass ? "pass" : "fail"}
                </span>
              </li>
            ))}
          </ul>
        </Panel>
      </div>

      <Panel title="Questions" className="mt-6">
        <fieldset className="flex flex-wrap items-center gap-1 border-b border-hair px-4 py-2">
          <legend className="sr-only">Filter by kind</legend>
          {["all", ...Object.keys(r.golden)].map((k) => (
            <button
              key={k}
              type="button"
              aria-pressed={kind === k}
              onClick={() => setKind(k)}
              className={clsx(
                "rounded-sm px-2.5 py-1 text-sm",
                kind === k ? "bg-ground font-semibold" : "text-ink-soft hover:text-ink",
              )}
            >
              {k === "all" ? "All" : (KINDS[k] ?? k)}
            </button>
          ))}
        </fieldset>
        {r.hiddenQuestions > 0 && (
          <p className="px-4 pt-3 text-sm text-ink-soft">
            {r.hiddenQuestions} questions concern documents this persona can't open and are withheld from this view.
          </p>
        )}
        <div className="overflow-x-auto">
          <table className="table-ruled mt-1 w-full text-sm">
            <thead>
              <tr>
                <th scope="col">Kind</th>
                <th scope="col">Asked as</th>
                <th scope="col">Question</th>
                <th scope="col">Result</th>
              </tr>
            </thead>
            <tbody>
              {questions.map((q) => (
                <tr key={q.id}>
                  <td className="whitespace-nowrap text-ink-soft">{KINDS[q.kind] ?? q.kind}</td>
                  <td>{q.persona}</td>
                  <td>{q.question}</td>
                  <td className="whitespace-nowrap">{result(q)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </Panel>
    </>
  );
}

const GATE_LABEL: Record<string, string> = {
  leaks: "Leaks (must be 0)",
  mustNotContainViolations: "Injected instructions in answers (must be 0)",
  recallAt5: "Recall@5, hybrid + rerank (at least 0.85)",
  positiveControl: "Positive controls found (at least 0.9)",
};

function sum(o: Record<string, number>) {
  return Object.values(o).reduce((a, b) => a + b, 0);
}

function result(q: EvalQuestion): string {
  if (q.kind === "leakage") return q.leaked ? "Leaked" : `No leak${q.positiveControl?.found ? ", control found" : ""}`;
  if (q.kind === "unanswerable") return q.abstained ? "Declined" : "Answered";
  if (q.abstained) return "Declined";
  const parts = [q.hit5 ? "found in top 5" : "missed in top 5"];
  if (q.factRecall !== null && q.factRecall !== undefined) parts.push(`facts ${Math.round(q.factRecall * 100)}%`);
  return parts.join(", ");
}

function Figure({
  value,
  label,
  detail,
  tone,
}: {
  value: string;
  label: string;
  detail: string;
  tone?: "good" | "bad";
}) {
  return (
    <div className="border border-hair bg-page px-4 py-3">
      <p className={clsx("text-2xl font-bold", tone === "good" && "text-public", tone === "bad" && "text-restricted")}>
        {value} <span className="text-base font-semibold text-ink">{label}</span>
      </p>
      <p className="mt-1 text-xs text-ink-soft">{detail}</p>
    </div>
  );
}
