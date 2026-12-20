import type { ReactNode } from "react";

export function Loading({ label = "Loading" }: { label?: string }) {
  return (
    <p className="px-4 py-6 text-sm text-ink-soft" aria-live="polite">
      {label}…
    </p>
  );
}

export function ErrorState({ error }: { error: unknown }) {
  const message = error instanceof Error ? error.message : "Something went wrong";
  return (
    <p className="rounded-sm border border-restricted bg-restricted-wash p-3 text-sm text-restricted" role="alert">
      {message}
    </p>
  );
}

export function Empty({ children }: { children: ReactNode }) {
  return <div className="rounded-sm border border-dashed border-hair p-6 text-sm text-ink-soft">{children}</div>;
}
