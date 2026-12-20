"use client";

import { useQuery } from "@tanstack/react-query";
import { X } from "lucide-react";
import Link from "next/link";
import { Dialog } from "radix-ui";
import { api } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import { departmentName, LABEL, sourceLabel } from "@/lib/classification";
import type { PassageView } from "@/lib/types";
import { Banner } from "../shell/Banner";
import { ErrorState, Loading } from "../ui/States";

/** Side drawer showing a cited passage in context, under its document's marking. */
export function SourceDrawer({
  chunkId,
  onClose,
  token,
  viewer,
}: {
  chunkId: number | null;
  onClose: () => void;
  token?: string | null;
  viewer?: string;
}) {
  const auth = useAuth();
  const who = viewer ?? auth.username;
  const passage = useQuery({
    queryKey: ["chunk", who, chunkId],
    queryFn: () => api<PassageView>(`/api/v1/chunks/${chunkId}`, token === undefined ? {} : { token }),
    enabled: chunkId !== null,
  });
  const p = passage.data;
  const before = p?.neighbors.filter((n) => n.ord < p.ord) ?? [];
  const after = p?.neighbors.filter((n) => n.ord > p.ord) ?? [];
  const redacted = p ? Object.entries(p.piiRedacted) : [];
  return (
    <Dialog.Root open={chunkId !== null} onOpenChange={(open) => !open && onClose()}>
      <Dialog.Portal>
        <Dialog.Overlay className="fixed inset-0 z-50 bg-ink/25" />
        <Dialog.Content className="fixed inset-y-0 right-0 z-50 flex w-full max-w-[720px] flex-col bg-page shadow-[-8px_0_32px_rgba(23,32,28,0.18)] focus:outline-none">
          {p ? (
            <Banner
              classification={p.classification}
              compartments={[...p.departments, ...(p.needToKnow ? [p.needToKnow] : [])]}
            />
          ) : (
            <div className="banner bg-hair py-1 text-xs">{"\u00a0"}</div>
          )}
          <div className="flex items-start justify-between gap-4 border-b border-hair px-6 py-4">
            <div>
              <Dialog.Title className="text-xl font-bold leading-snug">{p?.documentTitle ?? "Source"}</Dialog.Title>
              <Dialog.Description className="mt-0.5 text-sm text-ink-soft">
                {p
                  ? `${sourceLabel(p.sourceType)}, ${p.locator}. ${LABEL[p.classification]}${p.departments.length ? `, ${p.departments.map(departmentName).join(", ")}` : ""}. Passage ${p.ord + 1} of ${p.chunkCount}.`
                  : "Loading the passage"}
              </Dialog.Description>
            </div>
            <Dialog.Close className="rounded-sm p-1 text-ink-soft hover:bg-ground hover:text-ink" aria-label="Close">
              <X size={20} />
            </Dialog.Close>
          </div>
          <div className="flex-1 overflow-y-auto px-6 py-5">
            {passage.isLoading && <Loading label="Loading the passage" />}
            {passage.isError && <ErrorState error={passage.error} />}
            {p && (
              <div className="space-y-4">
                {(p.injectionSentences.length > 0 || redacted.length > 0) && (
                  <div className="space-y-1 rounded-sm bg-flag-wash px-3 py-2 text-sm text-flag">
                    {p.injectionSentences.length > 0 && (
                      <p>
                        {p.injectionSentences.length} {p.injectionSentences.length === 1 ? "sentence" : "sentences"} in
                        this passage read as instructions to an AI system. They are replaced with a marker before the
                        passage reaches the model, and shown struck through below.
                      </p>
                    )}
                    {redacted.length > 0 && (
                      <p>
                        Personal data was redacted at ingestion:{" "}
                        {redacted.map(([k, v]) => `${v} ${k === "ssn" ? "SSN" : k}`).join(", ")}.
                      </p>
                    )}
                  </div>
                )}
                {before.map((n) => (
                  <Neighbor key={n.chunkId} heading={n.heading} text={n.text} />
                ))}
                <section aria-label="Cited passage" className="border-l-[3px] border-ref bg-ref-wash/60 py-3 pl-4 pr-3">
                  <h3 className="mb-1 text-sm font-semibold text-ref">{p.heading}</h3>
                  <Passage text={p.text} struck={p.injectionSentences} />
                </section>
                {after.map((n) => (
                  <Neighbor key={n.chunkId} heading={n.heading} text={n.text} />
                ))}
                <p className="pt-2 text-sm">
                  <Link
                    href={`/documents/${p.documentId}`}
                    className="text-ref underline underline-offset-2"
                    onClick={onClose}
                  >
                    Open the whole document
                  </Link>
                </p>
              </div>
            )}
          </div>
        </Dialog.Content>
      </Dialog.Portal>
    </Dialog.Root>
  );
}

function Neighbor({ heading, text }: { heading: string; text: string }) {
  return (
    <section className="text-ink-soft">
      <h3 className="mb-1 text-sm font-semibold">{heading}</h3>
      <div className="prose-doc whitespace-pre-line text-[15px]">{text}</div>
    </section>
  );
}

function Passage({ text, struck }: { text: string; struck: string[] }) {
  if (struck.length === 0) return <div className="prose-doc whitespace-pre-line">{text}</div>;
  const pattern = new RegExp(`(${struck.map((s) => s.replace(/[.*+?^${}()|[\]\\]/g, "\\$&")).join("|")})`, "g");
  return (
    <div className="prose-doc whitespace-pre-line">
      {text.split(pattern).map((part, i) =>
        struck.includes(part) ? (
          <del key={i} className="bg-flag-wash text-flag decoration-flag" title="Removed before reaching the model">
            {part}
          </del>
        ) : (
          <span key={i}>{part}</span>
        ),
      )}
    </div>
  );
}
