"use client";

import { useQuery } from "@tanstack/react-query";
import Link from "next/link";
import { useParams } from "next/navigation";
import { useState } from "react";
import { SourceDrawer } from "@/components/answer/SourceDrawer";
import { Banner } from "@/components/shell/Banner";
import { Mark } from "@/components/ui/Mark";
import { ErrorState, Loading } from "@/components/ui/States";
import { ApiError, api } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import { LABEL, sourceLabel } from "@/lib/classification";
import { when } from "@/lib/format";
import type { DocumentDetail } from "@/lib/types";

export default function DocumentPage() {
  const { id } = useParams<{ id: string }>();
  const { username, ready } = useAuth();
  const [open, setOpen] = useState<number | null>(null);
  const doc = useQuery({
    queryKey: ["document", username, id],
    queryFn: () => api<DocumentDetail>(`/api/v1/documents/${id}`),
    enabled: ready,
    retry: false,
  });
  if (doc.isLoading || !ready) return <Loading />;
  if (doc.error instanceof ApiError && doc.error.status === 404)
    return (
      <div className="max-w-xl border border-hair bg-page p-6">
        <h1 className="text-xl font-bold">Document not found</h1>
        <p className="mt-2 text-ink-soft">
          It doesn't exist, or this persona can't open it. The two look the same on purpose.
        </p>
        <Link href="/documents" className="mt-4 inline-block text-ref underline underline-offset-2">
          Back to documents
        </Link>
      </div>
    );
  if (doc.isError) return <ErrorState error={doc.error} />;
  const d = doc.data!;
  const compartments = [...d.departments, ...(d.needToKnow ? [d.needToKnow] : [])];
  return (
    <article className="border border-hair bg-page">
      <Banner classification={d.classification} compartments={compartments} />
      <header className="border-b border-hair px-6 py-5">
        <Link href="/documents" className="text-sm text-ref underline underline-offset-2">
          Documents
        </Link>
        <h1 className="mt-1 text-2xl font-bold tracking-tight">{d.title}</h1>
        <dl className="mt-3 grid grid-cols-2 gap-x-8 gap-y-1 text-sm sm:grid-cols-4">
          <div>
            <dt className="text-ink-soft">Marking</dt>
            <dd className="mt-0.5 flex items-center gap-2">
              <Mark classification={d.classification} compartments={compartments} />
              {LABEL[d.classification]}
            </dd>
          </div>
          <div>
            <dt className="text-ink-soft">Source</dt>
            <dd className="mt-0.5">
              {sourceLabel(d.sourceType)}, {d.format}
            </dd>
          </div>
          <div>
            <dt className="text-ink-soft">Owner</dt>
            <dd className="mt-0.5">{d.owner ?? "-"}</dd>
          </div>
          <div>
            <dt className="text-ink-soft">Ingested</dt>
            <dd className="mt-0.5">
              {when(d.updatedAt)}, {d.chunkCount} passages
            </dd>
          </div>
        </dl>
      </header>
      <ol className="divide-y divide-hair-soft">
        {d.chunks.map((c) => {
          const flags = (c.flags ?? {}) as { injection?: unknown[]; pii_redacted?: Record<string, number> };
          return (
            <li key={c.chunkId}>
              <button
                type="button"
                onClick={() => setOpen(c.chunkId)}
                className="flex w-full items-baseline gap-4 px-6 py-2.5 text-left hover:bg-ground/60"
              >
                <span className="w-24 shrink-0 text-sm font-semibold text-ink-soft">{c.locator}</span>
                <span className="flex-1">
                  <span className="text-sm">{c.heading}</span>
                  {(flags.injection?.length ?? 0) > 0 && (
                    <span className="ml-2 rounded-sm bg-flag-wash px-1.5 py-px text-xs text-flag">
                      instruction-like text removed
                    </span>
                  )}
                  {flags.pii_redacted && (
                    <span className="ml-2 rounded-sm bg-flag-wash px-1.5 py-px text-xs text-flag">
                      personal data redacted
                    </span>
                  )}
                </span>
                <span className="text-xs text-ink-soft">{c.wordCount} words</span>
              </button>
            </li>
          );
        })}
      </ol>
      <SourceDrawer chunkId={open} onClose={() => setOpen(null)} />
    </article>
  );
}
