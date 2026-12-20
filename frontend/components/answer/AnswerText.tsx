"use client";

import clsx from "clsx";
import type { AnswerBlock, Citation } from "@/lib/types";

function uniqueCitations(citations: Citation[]): Citation[] {
  const seen = new Set<number>();
  return citations.filter((c) => {
    if (c.n === null || seen.has(c.n)) return false;
    seen.add(c.n);
    return true;
  });
}

/** Answer prose with superscript references; each opens the cited passage. */
export function AnswerText({
  blocks,
  streaming = false,
  onCite,
  onHover,
}: {
  blocks: AnswerBlock[];
  streaming?: boolean;
  onCite?: (chunkId: number) => void;
  onHover?: (n: number | null) => void;
}) {
  return (
    <div className={clsx("prose-doc whitespace-pre-line", streaming && "caret")}>
      {blocks.map((block, i) => (
        <span key={i}>
          {block.text}
          {uniqueCitations(block.citations).map((c) => (
            <sup key={c.n} className="ml-0.5 mr-0.5">
              <button
                type="button"
                className="inline-block rounded-sm px-0.5 font-sans text-[12px] font-bold leading-4 text-ref underline-offset-2 hover:bg-ref-wash hover:underline"
                onClick={() => c.chunkId !== null && onCite?.(c.chunkId)}
                onMouseEnter={() => onHover?.(c.n)}
                onMouseLeave={() => onHover?.(null)}
                onFocus={() => onHover?.(c.n)}
                onBlur={() => onHover?.(null)}
                aria-label={`Source ${c.n}: ${c.documentTitle ?? ""}${c.locator ? `, ${c.locator}` : ""}`}
              >
                {c.n}
              </button>
            </sup>
          ))}
        </span>
      ))}
    </div>
  );
}
