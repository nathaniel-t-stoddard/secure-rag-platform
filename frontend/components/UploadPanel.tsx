"use client";

import { useMutation, useQueryClient } from "@tanstack/react-query";
import clsx from "clsx";
import { type FormEvent, useMemo, useState } from "react";
import { api } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import { CLASSIFICATIONS, departmentName, LABEL, RANK } from "@/lib/classification";
import type { Classification } from "@/lib/types";
import { Mark } from "./ui/Mark";

const ACCEPT = ".pdf,.docx,.md,.markdown,.html,.htm,.txt";

/** Upload a document with labels. Options are limited to access the uploader holds; the API and RLS check again. */
export function UploadPanel() {
  const { user, username } = useAuth();
  const queryClient = useQueryClient();
  const [file, setFile] = useState<File | null>(null);
  const [title, setTitle] = useState("");
  const [classification, setClassification] = useState<Classification>("INTERNAL");
  const [departments, setDepartments] = useState<string[]>([]);
  const [needToKnow, setNeedToKnow] = useState("");
  const levels = CLASSIFICATIONS.filter((c) => user && RANK[c] <= RANK[user.clearance]);

  const problem = useMemo(() => {
    if (!file) return "Choose a file";
    if (file.size > 10 * 1024 * 1024) return "Files are limited to 10 MB";
    if ((classification === "CONFIDENTIAL" || classification === "RESTRICTED") && departments.length === 0)
      return `${LABEL[classification]} documents must name at least one department`;
    if (classification === "PUBLIC" && (departments.length > 0 || needToKnow))
      return "Public documents can't be limited to departments or groups";
    return null;
  }, [file, classification, departments, needToKnow]);

  const upload = useMutation({
    mutationFn: () => {
      const form = new FormData();
      form.set("file", file as File);
      form.set("classification", classification);
      form.set("departments", departments.join(","));
      form.set("needToKnow", needToKnow);
      form.set("title", title);
      return api<{ documentId: string; jobId: number; status: string }>("/api/v1/documents", { form });
    },
    onSuccess: () => {
      setFile(null);
      setTitle("");
      void queryClient.invalidateQueries({ queryKey: ["jobs", username] });
      void queryClient.invalidateQueries({ queryKey: ["documents", username] });
    },
  });

  if (!user) return null;
  const submit = (e: FormEvent) => {
    e.preventDefault();
    if (!problem) upload.mutate();
  };
  return (
    <form onSubmit={submit} className="space-y-4 px-4 py-4" aria-describedby="upload-help">
      <p id="upload-help" className="text-sm text-ink-soft">
        You can label a document only with access you hold yourself. It is parsed, screened for instruction-like text
        and personal data, embedded and searchable within seconds once the worker picks it up.
      </p>
      <div>
        <label htmlFor="upload-file" className="mb-1 block text-sm font-semibold">
          File
        </label>
        <input
          id="upload-file"
          type="file"
          accept={ACCEPT}
          onChange={(e) => setFile(e.target.files?.[0] ?? null)}
          className="block w-full text-sm file:mr-3 file:rounded-sm file:border file:border-hair file:bg-ground file:px-3 file:py-1.5 file:text-sm"
        />
        <p className="mt-1 text-xs text-ink-soft">PDF, Word, Markdown, HTML or plain text, up to 10 MB.</p>
      </div>
      <div>
        <label htmlFor="upload-title" className="mb-1 block text-sm font-semibold">
          Title <span className="font-normal text-ink-soft">(optional; defaults to the file name)</span>
        </label>
        <input
          id="upload-title"
          value={title}
          maxLength={200}
          onChange={(e) => setTitle(e.target.value)}
          className="w-full border border-hair px-2.5 py-1.5 text-sm outline-none focus:border-ref"
        />
      </div>
      <fieldset>
        <legend className="mb-1 text-sm font-semibold">Classification</legend>
        <div className="flex flex-wrap gap-2">
          {levels.map((c) => (
            <label
              key={c}
              className={clsx(
                "flex cursor-pointer items-center gap-2 rounded-sm border px-2.5 py-1.5 text-sm",
                classification === c ? "border-ink bg-ground" : "border-hair",
              )}
            >
              <input
                type="radio"
                name="classification"
                value={c}
                checked={classification === c}
                onChange={() => {
                  setClassification(c);
                  if (c === "PUBLIC") {
                    setDepartments([]);
                    setNeedToKnow("");
                  }
                }}
                className="sr-only"
              />
              <Mark classification={c} compartments={[]} />
              {LABEL[c]}
            </label>
          ))}
        </div>
      </fieldset>
      {classification !== "PUBLIC" && user.departments.length > 0 && (
        <fieldset>
          <legend className="mb-1 text-sm font-semibold">Departments</legend>
          <div className="flex flex-wrap gap-3">
            {user.departments.map((d) => (
              <label key={d} className="flex items-center gap-1.5 text-sm">
                <input
                  type="checkbox"
                  checked={departments.includes(d)}
                  onChange={(e) => setDepartments((ds) => (e.target.checked ? [...ds, d] : ds.filter((x) => x !== d)))}
                />
                {departmentName(d)}
              </label>
            ))}
          </div>
        </fieldset>
      )}
      {classification !== "PUBLIC" && user.needToKnow.length > 0 && (
        <div>
          <label htmlFor="upload-ntk" className="mb-1 block text-sm font-semibold">
            Need-to-know group <span className="font-normal text-ink-soft">(optional)</span>
          </label>
          <select
            id="upload-ntk"
            value={needToKnow}
            onChange={(e) => setNeedToKnow(e.target.value)}
            className="border border-hair bg-page px-2 py-1.5 text-sm"
          >
            <option value="">None</option>
            {user.needToKnow.map((g) => (
              <option key={g} value={g}>
                {g}
              </option>
            ))}
          </select>
        </div>
      )}
      <div className="flex flex-wrap items-center gap-3">
        <button
          type="submit"
          disabled={Boolean(problem) || upload.isPending}
          className="rounded-sm bg-ink px-4 py-2 text-sm font-semibold text-white disabled:opacity-40"
        >
          {upload.isPending ? "Uploading" : "Upload and ingest"}
        </button>
        {problem && file && <span className="text-sm text-flag">{problem}</span>}
        {upload.isError && (
          <span className="text-sm text-restricted" role="alert">
            {upload.error.message}
          </span>
        )}
        {upload.isSuccess && (
          <span className="text-sm text-public" role="status">
            Queued for ingestion.
          </span>
        )}
      </div>
    </form>
  );
}
