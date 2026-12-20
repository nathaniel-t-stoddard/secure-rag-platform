"use client";

import { useQuery } from "@tanstack/react-query";
import Link from "next/link";
import { PageHeader, Panel } from "@/components/ui/PageHeader";
import { Empty, ErrorState, Loading } from "@/components/ui/States";
import { api } from "@/lib/api";
import { isAdmin, useAuth } from "@/lib/auth";
import { ms, usd, when } from "@/lib/format";
import type { TraceRow } from "@/lib/types";

const MODE: Record<string, string> = { model: "Model", extractive: "Quoted", abstained: "No answer" };

export default function ActivityPage() {
  const { user, username, ready } = useAuth();
  const traces = useQuery({
    queryKey: ["traces", username],
    queryFn: () => api<TraceRow[]>("/api/v1/traces?limit=100"),
    enabled: ready,
  });
  const admin = isAdmin(user);
  return (
    <>
      <PageHeader title="Activity">
        {admin
          ? "Your questions, plus other people's whose every retrieved source you are cleared to read. A trace that touched anything beyond your access stays hidden, even from administrators."
          : "Every question this persona asked: what was retrieved, how the answer was produced, time and cost. Nobody else's questions appear here."}
      </PageHeader>
      <Panel>
        {traces.isLoading && <Loading />}
        {traces.isError && <ErrorState error={traces.error} />}
        {traces.data?.length === 0 && (
          <div className="p-4">
            <Empty>
              No questions yet.{" "}
              <Link href="/" className="text-ref underline">
                Ask one
              </Link>{" "}
              and its trace appears here.
            </Empty>
          </div>
        )}
        {traces.data && traces.data.length > 0 && (
          <div className="overflow-x-auto">
            <table className="table-ruled w-full text-sm">
              <thead>
                <tr>
                  <th scope="col">When</th>
                  {admin && <th scope="col">Asked by</th>}
                  <th scope="col">Question</th>
                  <th scope="col">Answer</th>
                  <th scope="col">Grounded</th>
                  <th scope="col" className="text-right">
                    Retrieved
                  </th>
                  <th scope="col" className="text-right">
                    Time
                  </th>
                  <th scope="col" className="text-right">
                    Cost
                  </th>
                </tr>
              </thead>
              <tbody>
                {traces.data.map((t) => (
                  <tr key={t.traceId}>
                    <td className="whitespace-nowrap text-ink-soft">{when(t.createdAt)}</td>
                    {admin && <td>{t.username}</td>}
                    <td>
                      <Link href={`/activity/${t.traceId}`} className="hover:text-ref hover:underline">
                        {t.question}
                      </Link>
                    </td>
                    <td className="whitespace-nowrap">{MODE[t.answerMode ?? "abstained"]}</td>
                    <td>{t.grounded === null ? "-" : t.grounded ? "Yes" : "No"}</td>
                    <td className="text-right">{t.sources}</td>
                    <td className="whitespace-nowrap text-right">{ms(t.totalMs)}</td>
                    <td className="text-right">{usd(t.costUsd)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </Panel>
    </>
  );
}
