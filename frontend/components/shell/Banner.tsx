import clsx from "clsx";
import { Fragment } from "react";
import { bannerText, SOLID } from "@/lib/classification";
import type { Classification, Persona } from "@/lib/types";

/** A marking banner: for the reader's access (persona) or for one document (classification). */
export function Banner({
  persona,
  classification,
  compartments = [],
  className,
}: {
  persona?: Pick<Persona, "clearance" | "departments" | "needToKnow"> | null;
  classification?: Classification;
  compartments?: string[];
  className?: string;
}) {
  const level = persona?.clearance ?? classification ?? "PUBLIC";
  const label = persona
    ? bannerText(persona)
    : [`CORVANE ${level}`, ...(compartments.length ? [compartments.join(" / ").toUpperCase()] : [])].join(" // ");
  if (persona === null) {
    // Still signing in: a neutral bar, so no marking is shown before the reader's access is known.
    return (
      <div className={clsx("banner bg-ink-soft py-1 text-xs", className)} aria-hidden>
        {"\u00a0"}
      </div>
    );
  }
  return (
    <div
      className={clsx("banner py-1 text-center text-xs font-bold", SOLID[level], className)}
      role="note"
      aria-label={persona ? `Your access: ${label}` : `Document marking: ${label}`}
    >
      {/* Wrap between words only: a group like IR-2026-014 must not break at its hyphens. */}
      {label.split(" ").map((word, i) => (
        <Fragment key={i}>
          {i > 0 && " "}
          <span className="whitespace-nowrap">{word}</span>
        </Fragment>
      ))}
    </div>
  );
}
