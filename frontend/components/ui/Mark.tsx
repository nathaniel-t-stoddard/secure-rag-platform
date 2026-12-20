import clsx from "clsx";
import { LABEL, LETTER, WASH } from "@/lib/classification";
import type { Classification } from "@/lib/types";

/** Portion mark: the classification letter, then compartments, e.g. (C) HR. */
export function Mark({
  classification,
  compartments,
  title,
  className,
}: {
  classification: Classification;
  compartments: string[];
  title?: string;
  className?: string;
}) {
  const full = [LABEL[classification], ...compartments].join(", ");
  return (
    <span
      className={clsx(
        "inline-flex shrink-0 items-center gap-1 rounded-sm px-1.5 py-px text-xs font-bold tracking-wider",
        WASH[classification],
        className,
      )}
      title={title ?? full}
    >
      <span aria-hidden>({LETTER[classification]})</span>
      {compartments.length > 0 && <span aria-hidden>{compartments.join(" ")}</span>}
      <span className="sr-only">{full}</span>
    </span>
  );
}
