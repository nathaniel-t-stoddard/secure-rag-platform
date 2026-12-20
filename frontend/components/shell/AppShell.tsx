"use client";

import clsx from "clsx";
import Link from "next/link";
import { usePathname } from "next/navigation";
import type { ReactNode } from "react";
import { isAdmin, useAuth } from "@/lib/auth";
import { Banner } from "./Banner";
import { PersonaSwitcher } from "./PersonaSwitcher";

const NAV = [
  { href: "/", label: "Ask" },
  { href: "/compare", label: "Compare" },
  { href: "/documents", label: "Documents" },
  { href: "/activity", label: "Activity" },
  { href: "/evaluation", label: "Evaluation" },
  { href: "/admin", label: "Admin", admin: true },
];

export function AppShell({ children }: { children: ReactNode }) {
  const { user, error } = useAuth();
  const pathname = usePathname();
  const active = (href: string) => (href === "/" ? pathname === "/" : pathname.startsWith(href));
  return (
    <div className="flex min-h-screen flex-col">
      <a href="#main" className="sr-only focus:not-sr-only focus:absolute focus:left-2 focus:top-8 focus:bg-page">
        Skip to content
      </a>
      <Banner persona={user} className="sticky top-0 z-40" />
      <header className="border-b border-hair bg-page">
        <div className="mx-auto flex max-w-[1400px] flex-wrap items-center gap-x-8 gap-y-2 px-5 py-2.5">
          <Link href="/" className="text-lg font-bold tracking-tight">
            Corvane Assistant
          </Link>
          <nav aria-label="Main" className="flex flex-1 flex-wrap gap-1">
            {NAV.filter((n) => !n.admin || isAdmin(user)).map((n) => (
              <Link
                key={n.href}
                href={n.href}
                aria-current={active(n.href) ? "page" : undefined}
                className={clsx(
                  "rounded-sm px-2.5 py-1.5 text-sm",
                  active(n.href) ? "bg-ground font-semibold text-ink" : "text-ink-soft hover:text-ink",
                )}
              >
                {n.label}
              </Link>
            ))}
          </nav>
          <PersonaSwitcher />
        </div>
      </header>
      <main id="main" className="mx-auto w-full max-w-[1400px] flex-1 px-5 py-6">
        {error ? (
          <p
            className="rounded-sm border border-restricted bg-restricted-wash p-4 text-sm text-restricted"
            role="alert"
          >
            Can't reach the API: {error}. Start the stack with <code>make up</code>, or the API with{" "}
            <code>make dev-api</code>.
          </p>
        ) : (
          children
        )}
      </main>
      <footer className="mx-auto w-full max-w-[1400px] px-5 pb-4 text-xs text-ink-soft">
        Corvane Federal Systems is fictional and its documents are synthetic. NIST SP 800-53 and FAR excerpts are public
        domain.
      </footer>
      <Banner persona={user} />
    </div>
  );
}
