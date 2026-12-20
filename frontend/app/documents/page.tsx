"use client";

import { useQuery } from "@tanstack/react-query";
import clsx from "clsx";
import Link from "next/link";
import { useMemo, useState } from "react";
import { UploadPanel } from "@/components/UploadPanel";
import { Mark } from "@/components/ui/Mark";
import { PageHeader, Panel } from "@/components/ui/PageHeader";
import { Empty, ErrorState, Loading } from "@/components/ui/States";
import { api } from "@/lib/api";
import { canUpload, useAuth } from "@/lib/auth";
import { sourceLabel } from "@/lib/classification";
import { when } from "@/lib/format";
import type { DocumentRow, IngestJob } from "@/lib/types";

const FILTERS = [
  { key: "all", label: "All" },
  { key: "company", label: "Corvane" },
  { key: "nist", label: "NIST SP 800-53" },
  { key: "far", label: "FAR" },
  { key: "upload", label: "Uploaded" },
];

export default function DocumentsPage() {
  const { user, username, ready } = useAuth();
  const [filter, setFilter] = useState("all");
  const [search, setSearch] = useState("");
  const docs = useQuery({
    queryKey: ["documents", username],
    queryFn: () => api<DocumentRow[]>("/api/v1/documents"),
    enabled: ready,
  });
  const uploader = canUpload(user);
  const jobs = useQuery({
    queryKey: ["jobs", username],
    queryFn: () => api<IngestJob[]>("/api/v1/ingest/jobs?limit=20"),
    enabled: ready && uploader,
    refetchInterval: (q) => (q.state.data?.some((j) => j.status === "queued" || j.status === "running") ? 1500 : false),
  });
  const rows = useMemo(
    () =>
      (docs.data ?? []).filter(
        (d) =>
          (filter === "all" || d.sourceType === filter) &&
          (search === "" || d.title.toLowerCase().includes(search.toLowerCase())),
      ),
    [docs.data, filter, search],
  );

  return (
    <>
      <PageHeader title="Documents">
        {docs.data
          ? `You can open ${docs.data.length} documents. This list, search and every answer come from the same rows, filtered by Postgres row-level security.`
          : "The documents this persona can open."}
      </PageHeader>
      <div className={clsx("grid gap-6", uploader && "xl:grid-cols-[minmax(0,1fr)_400px]")}>
        <Panel>
          <div className="flex flex-wrap items-center gap-2 border-b border-hair px-4 py-2.5">
            <fieldset className="flex flex-wrap gap-1">
              <legend className="sr-only">Filter by source</legend>
              {FILTERS.map((f) => (
                <button
                  key={f.key}
                  type="button"
                  aria-pressed={filter === f.key}
                  onClick={() => setFilter(f.key)}
                  className={clsx(
                    "rounded-sm px-2.5 py-1 text-sm",
                    filter === f.key ? "bg-ground font-semibold" : "text-ink-soft hover:text-ink",
                  )}
                >
                  {f.label}
                </button>
              ))}
            </fieldset>
            <label htmlFor="doc-search" className="sr-only">
              Filter by title
            </label>
            <input
              id="doc-search"
              placeholder="Filter by title"
              value={search}
              onChange={(e) => setSearch(e.target.value)}
              className="ml-auto w-56 border border-hair px-2.5 py-1 text-sm outline-none focus:border-ref"
            />
          </div>
          {docs.isLoading && <Loading />}
          {docs.isError && <ErrorState error={docs.error} />}
          {docs.data && rows.length === 0 && (
            <div className="p-4">
              <Empty>No documents match this filter.</Empty>
            </div>
          )}
          {rows.length > 0 && (
            <div className="overflow-x-auto">
              <table className="table-ruled w-full text-sm">
                <thead>
                  <tr>
                    <th scope="col">Marking</th>
                    <th scope="col">Title</th>
                    <th scope="col">Source</th>
                    <th scope="col" className="text-right">
                      Passages
                    </th>
                    <th scope="col">Status</th>
                  </tr>
                </thead>
                <tbody>
                  {rows.map((d) => (
                    <tr key={d.documentId}>
                      <td>
                        <Mark
                          classification={d.classification}
                          compartments={[...d.departments, ...(d.needToKnow ? [d.needToKnow] : [])]}
                        />
                      </td>
                      <td>
                        <Link
                          href={`/documents/${d.documentId}`}
                          className="font-semibold hover:text-ref hover:underline"
                        >
                          {d.title}
                        </Link>
                        {d.owner && <span className="block text-xs text-ink-soft">{d.owner}</span>}
                      </td>
                      <td className="whitespace-nowrap text-ink-soft">
                        {sourceLabel(d.sourceType)}, {d.format}
                      </td>
                      <td className="text-right">{d.chunkCount}</td>
                      <td className={clsx("whitespace-nowrap", d.status === "failed" && "text-restricted")}>
                        {d.status === "ready" ? "Ready" : d.status === "failed" ? `Failed: ${d.error ?? ""}` : "Queued"}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </Panel>
        {uploader && (
          <div className="space-y-6">
            <Panel title="Upload a document">
              <UploadPanel />
            </Panel>
            <Panel title="Ingestion jobs">
              {jobs.data && jobs.data.length === 0 && (
                <p className="px-4 py-3 text-sm text-ink-soft">No ingestion jobs for documents you can open.</p>
              )}
              {jobs.data && jobs.data.length > 0 && (
                <ul className="divide-y divide-hair-soft">
                  {jobs.data.map((j) => (
                    <li key={j.jobId} className="flex items-start gap-3 px-4 py-2.5 text-sm">
                      <Mark classification={j.classification} compartments={[]} />
                      <span className="min-w-0 flex-1">
                        <Link href={`/documents/${j.documentId}`} className="font-semibold hover:underline">
                          {j.title}
                        </Link>
                        <span className="block text-xs text-ink-soft">
                          {when(j.enqueuedAt)}
                          {j.error && `, ${j.error}`}
                        </span>
                      </span>
                      <span
                        className={clsx(
                          "text-xs",
                          j.status === "failed" ? "text-restricted" : j.status === "done" ? "text-public" : "text-flag",
                        )}
                      >
                        {j.status === "done" ? `${j.chunks} passages` : j.status}
                      </span>
                    </li>
                  ))}
                </ul>
              )}
            </Panel>
          </div>
        )}
      </div>
    </>
  );
}
