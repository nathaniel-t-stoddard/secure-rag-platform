"use client";

import { useQuery } from "@tanstack/react-query";
import { Check, ChevronDown } from "lucide-react";
import { DropdownMenu } from "radix-ui";
import { api } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import { departmentName, LABEL } from "@/lib/classification";
import type { Persona } from "@/lib/types";
import { Mark } from "../ui/Mark";

export function usePersonas() {
  return useQuery({
    queryKey: ["personas"],
    queryFn: () => api<Persona[]>("/api/v1/auth/personas", { token: null }),
    staleTime: Number.POSITIVE_INFINITY,
  });
}

export function PersonaSwitcher() {
  const { user, username, setUsername } = useAuth();
  const personas = usePersonas();
  return (
    <DropdownMenu.Root>
      <DropdownMenu.Trigger
        className="flex items-center gap-2 rounded-sm border border-hair bg-page px-3 py-1.5 text-left text-sm hover:border-ink-soft"
        aria-label="Switch persona"
      >
        <span>
          <span className="block font-semibold leading-tight">{user?.displayName ?? "Signing in"}</span>
          <span className="block text-xs leading-tight text-ink-soft">{user?.title ?? "\u00a0"}</span>
        </span>
        <ChevronDown size={16} aria-hidden />
      </DropdownMenu.Trigger>
      <DropdownMenu.Portal>
        <DropdownMenu.Content
          align="end"
          sideOffset={6}
          className="z-50 w-[22rem] rounded-sm border border-hair bg-page p-1 shadow-[0_6px_24px_rgba(23,32,28,0.14)]"
        >
          <DropdownMenu.Label className="px-3 pb-1 pt-2 text-xs text-ink-soft">
            Demo personas. Each sees only the documents its clearance, departments and groups allow.
          </DropdownMenu.Label>
          {(personas.data ?? []).map((p) => (
            <DropdownMenu.Item
              key={p.username}
              onSelect={() => setUsername(p.username)}
              className="flex cursor-default items-start gap-3 rounded-sm px-3 py-2 outline-none data-[highlighted]:bg-ground"
            >
              <Mark classification={p.clearance} compartments={[]} title={`Cleared to ${LABEL[p.clearance]}`} />
              <span className="min-w-0 flex-1">
                <span className="block text-sm font-semibold">{p.displayName}</span>
                <span className="block text-xs text-ink-soft">
                  {p.title}
                  {p.departments.length > 0 && `, ${p.departments.map(departmentName).join(", ")}`}
                  {p.needToKnow.length > 0 && `; on ${p.needToKnow.join(", ")}`}
                </span>
              </span>
              {p.username === username && <Check size={16} className="mt-1 text-ref" aria-label="Current persona" />}
            </DropdownMenu.Item>
          ))}
        </DropdownMenu.Content>
      </DropdownMenu.Portal>
    </DropdownMenu.Root>
  );
}
