"use client";

import { ArrowUp } from "lucide-react";
import { type FormEvent, useState } from "react";

export function AskBox({
  onAsk,
  busy,
  placeholder = "Ask about a policy, standard, contract clause or control",
}: {
  onAsk: (question: string) => void;
  busy: boolean;
  placeholder?: string;
}) {
  const [value, setValue] = useState("");
  const submit = (e?: FormEvent) => {
    e?.preventDefault();
    const q = value.trim();
    if (q.length < 3 || busy) return;
    onAsk(q);
    setValue("");
  };
  return (
    <form onSubmit={submit} className="flex items-end gap-2 border border-hair bg-page p-2 focus-within:border-ref">
      <label htmlFor="ask" className="sr-only">
        Question
      </label>
      <textarea
        id="ask"
        rows={2}
        value={value}
        maxLength={1000}
        onChange={(e) => setValue(e.target.value)}
        onKeyDown={(e) => {
          if (e.key === "Enter" && !e.shiftKey) {
            e.preventDefault();
            submit();
          }
        }}
        placeholder={placeholder}
        className="min-h-[3rem] flex-1 resize-none bg-transparent px-2 py-1 outline-none placeholder:text-ink-soft"
      />
      <button
        type="submit"
        disabled={busy || value.trim().length < 3}
        className="flex items-center gap-1.5 rounded-sm bg-ink px-3 py-2 text-sm font-semibold text-white disabled:opacity-40"
      >
        <ArrowUp size={16} aria-hidden />
        Ask
      </button>
    </form>
  );
}
