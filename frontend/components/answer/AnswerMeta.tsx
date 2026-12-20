import Link from "next/link";
import { ms, usd } from "@/lib/format";
import type { FinalAnswer } from "@/lib/types";

const MODE_TEXT: Record<FinalAnswer["answerMode"], (f: FinalAnswer) => string> = {
  model: (f) => (f.replayed ? `Written by ${f.model ?? "Claude"}, replayed from a recording` : `Written by ${f.model}`),
  extractive: () => "Quoted from the sources, no model call",
  abstained: () => "Same reply whether the answer isn't in the corpus or isn't in documents you can open",
};

/** One line under an answer: how it was produced, whether it's grounded, time and cost. */
export function AnswerMeta({ final, showTrace = true }: { final: FinalAnswer; showTrace?: boolean }) {
  const g = final.grounding;
  return (
    <p className="mt-3 flex flex-wrap gap-x-4 gap-y-1 text-xs text-ink-soft">
      <span>{MODE_TEXT[final.answerMode](final)}</span>
      {g && (
        <span className={g.grounded ? "" : "text-flag"}>
          {g.citedClaims} of {g.claims} statements cited
          {g.unsupportedNumbers.length > 0 && `, unsupported figures: ${g.unsupportedNumbers.join(", ")}`}
        </span>
      )}
      <span>{ms(final.timings.totalMs)}</span>
      <span>{usd(final.costUsd)}</span>
      {showTrace && final.traceId && (
        <Link href={`/activity/${final.traceId}`} className="text-ref underline underline-offset-2">
          Trace
        </Link>
      )}
    </p>
  );
}
