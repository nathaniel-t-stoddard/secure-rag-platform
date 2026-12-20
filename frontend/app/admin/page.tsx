"use client";

import { useQuery } from "@tanstack/react-query";
import { Mark } from "@/components/ui/Mark";
import { PageHeader, Panel } from "@/components/ui/PageHeader";
import { ErrorState, Loading } from "@/components/ui/States";
import { ApiError, api } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import { LABEL } from "@/lib/classification";
import { ms, usd } from "@/lib/format";
import type { AdminSummary } from "@/lib/types";

export default function AdminPage() {
  const { username, ready } = useAuth();
  const summary = useQuery({
    queryKey: ["admin", username],
    queryFn: () => api<AdminSummary>("/api/v1/admin/summary"),
    enabled: ready,
    retry: false,
  });
  if (summary.isLoading || !ready) return <Loading />;
  if (summary.error instanceof ApiError && summary.error.status === 403)
    return (
      <div className="max-w-xl border border-hair bg-page p-6">
        <h1 className="text-xl font-bold">Administrators only</h1>
        <p className="mt-2 text-ink-soft">Switch to Sam Okoro, the platform administrator, to see this page.</p>
      </div>
    );
  if (summary.isError) return <ErrorState error={summary.error} />;
  const s = summary.data!;
  const total = s.corpus.reduce((a, r) => a + r.documents, 0);
  const u = s.last7Days;
  return (
    <>
      <PageHeader title="Admin">
        Running the platform doesn't require reading its content. These counts come from database functions that return
        numbers only, so an administrator cleared to Internal can see how many Restricted documents exist without
        opening any of them. You can open {s.documentsYouCanRead} of {total}.
      </PageHeader>
      <div className="grid gap-6 lg:grid-cols-2">
        <Panel title="Corpus by marking">
          <table className="table-ruled w-full text-sm">
            <thead>
              <tr>
                <th scope="col">Marking</th>
                <th scope="col" className="text-right">
                  Documents
                </th>
                <th scope="col" className="text-right">
                  Passages
                </th>
                <th scope="col" className="text-right">
                  Ready
                </th>
                <th scope="col" className="text-right">
                  Failed
                </th>
              </tr>
            </thead>
            <tbody>
              {s.corpus.map((r) => (
                <tr key={r.classification}>
                  <td className="flex items-center gap-2">
                    <Mark classification={r.classification} compartments={[]} />
                    {LABEL[r.classification]}
                  </td>
                  <td className="text-right">{r.documents}</td>
                  <td className="text-right">{r.chunks}</td>
                  <td className="text-right">{r.ready}</td>
                  <td className="text-right">{r.failed}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </Panel>
        <Panel title="Questions, last 7 days">
          <dl className="grid grid-cols-[1fr_auto] gap-x-4 gap-y-1.5 px-4 py-3 text-sm">
            <dt>Questions asked</dt>
            <dd className="text-right">{u.queries}</dd>
            <dt>Declined</dt>
            <dd className="text-right">{u.abstained}</dd>
            <dt>Latency p50 / p95</dt>
            <dd className="text-right">
              {ms(u.p50Ms)} / {ms(u.p95Ms)}
            </dd>
            <dt>Model spend</dt>
            <dd className="text-right">{usd(u.costUsd)}</dd>
          </dl>
        </Panel>
      </div>
    </>
  );
}
