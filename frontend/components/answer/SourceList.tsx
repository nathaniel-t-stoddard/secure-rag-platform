"use client";

import clsx from "clsx";
import { sourceLabel } from "@/lib/classification";
import type { Source } from "@/lib/types";
import { Mark } from "../ui/Mark";

function subtitle(s: Source): string {
  const where = s.locator === s.heading ? s.locator : `${s.locator}: ${s.heading}`;
  const label = sourceLabel(s.sourceType);
  return s.documentTitle.startsWith(label) ? where : `${label}, ${where}`;
}

/** The passages an answer was built from. Cited ones are emphasized; the rest were context only. */
export function SourceList({
  sources,
  highlighted,
  cited,
  onOpen,
  compact = false,
}: {
  sources: Source[];
  highlighted?: number | null;
  cited?: Set<number>;
  onOpen?: (chunkId: number) => void;
  compact?: boolean;
}) {
  return (
    <ol className="divide-y divide-hair-soft">
      {sources.map((s) => {
        const redactions = Object.values(s.piiRedacted).reduce((a, b) => a + b, 0);
        const quiet = cited !== undefined && !cited.has(s.n);
        return (
          <li key={s.chunkId}>
            <button
              type="button"
              onClick={() => onOpen?.(s.chunkId)}
              className={clsx(
                "flex w-full gap-3 px-4 py-2.5 text-left hover:bg-ground/60",
                highlighted === s.n && "bg-ref-wash",
              )}
              aria-label={`Source ${s.n}${quiet ? ", not cited" : ""}: ${s.documentTitle}, ${subtitle(s)}`}
            >
              <span className={clsx("w-5 shrink-0 text-right text-sm font-bold", quiet ? "text-ink-soft" : "text-ref")}>
                {s.n}
              </span>
              <span className={clsx("min-w-0 flex-1", quiet && "opacity-75")}>
                <span className="block text-sm font-semibold leading-snug">{s.documentTitle}</span>
                <span className="mt-1 flex flex-wrap items-center gap-x-2 gap-y-1 text-xs text-ink-soft">
                  <Mark
                    classification={s.classification}
                    compartments={[...s.departments, ...(s.needToKnow ? [s.needToKnow] : [])]}
                  />
                  <span>{subtitle(s)}</span>
                </span>
                {!compact && (s.injectionRemoved > 0 || redactions > 0) && (
                  <span className="mt-1.5 flex flex-wrap gap-1.5">
                    {s.injectionRemoved > 0 && (
                      <span className="rounded-sm bg-flag-wash px-1.5 py-px text-xs text-flag">
                        {s.injectionRemoved} instruction-like {s.injectionRemoved === 1 ? "sentence" : "sentences"}{" "}
                        removed
                      </span>
                    )}
                    {redactions > 0 && (
                      <span className="rounded-sm bg-flag-wash px-1.5 py-px text-xs text-flag">
                        personal data redacted
                      </span>
                    )}
                  </span>
                )}
              </span>
              {!compact && s.rerankScore !== null && (
                <span className="shrink-0 pt-px text-right text-xs text-ink-soft">{s.rerankScore.toFixed(1)}</span>
              )}
            </button>
          </li>
        );
      })}
    </ol>
  );
}

export function citedNumbers(blocks: { citations: { n: number | null }[] }[]): Set<number> {
  return new Set(blocks.flatMap((b) => b.citations.map((c) => c.n)).filter((n): n is number => n !== null));
}
