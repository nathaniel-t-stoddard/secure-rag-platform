import { ms } from "@/lib/format";

const STAGES = [
  { key: "embed", label: "Embed question", color: "#7a9a8a" },
  { key: "dense", label: "Vector search", color: "#2f4f6f" },
  { key: "keyword", label: "Keyword search", color: "#5f7f9f" },
  { key: "fetch", label: "Fetch", color: "#a3b3aa" },
  { key: "rerank", label: "Rerank", color: "#1a5a8a" },
];

/** Where retrieval time went, as one proportional bar with a legend. */
export function StageBar({ timings }: { timings: Record<string, number | null | undefined> }) {
  const parts = STAGES.map((s) => ({ ...s, value: Number(timings[s.key] ?? 0) })).filter((s) => s.value > 0);
  const total = parts.reduce((a, b) => a + b.value, 0);
  if (total === 0) return null;
  return (
    <figure>
      <figcaption className="mb-1.5 flex justify-between text-xs text-ink-soft">
        <span>Retrieval</span>
        <span>{ms(Number(timings.total ?? total))}</span>
      </figcaption>
      <div className="flex h-2 overflow-hidden rounded-sm bg-hair-soft" aria-hidden>
        {parts.map((p) => (
          <span key={p.key} style={{ width: `${(p.value / total) * 100}%`, background: p.color }} />
        ))}
      </div>
      <ul className="mt-2 grid grid-cols-2 gap-x-4 gap-y-0.5 text-xs text-ink-soft">
        {parts.map((p) => (
          <li key={p.key} className="flex items-center gap-1.5">
            <span className="inline-block size-2 rounded-[1px]" style={{ background: p.color }} aria-hidden />
            <span className="flex-1">{p.label}</span>
            <span>{ms(p.value)}</span>
          </li>
        ))}
      </ul>
    </figure>
  );
}
