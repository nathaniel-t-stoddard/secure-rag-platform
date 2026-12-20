"use client";

import { useQueryClient } from "@tanstack/react-query";
import { createContext, type ReactNode, useCallback, useContext, useEffect, useMemo, useState } from "react";
import { api, setToken } from "./api";
import type { Persona } from "./types";

interface AuthState {
  username: string;
  user: Persona | null;
  token: string | null;
  ready: boolean;
  error: string | null;
  setUsername: (u: string) => void;
}

const AuthContext = createContext<AuthState | null>(null);
const STORAGE_KEY = "secure-rag.persona";
export const DEFAULT_PERSONA = "engineer";

export async function demoLogin(username: string): Promise<{ token: string; user: Persona }> {
  return api<{ token: string; user: Persona }>("/api/v1/auth/demo-login", { body: { username }, token: null });
}

export function AuthProvider({ children }: { children: ReactNode }) {
  const queryClient = useQueryClient();
  const [username, setUsernameState] = useState(DEFAULT_PERSONA);
  const [user, setUser] = useState<Persona | null>(null);
  const [token, setTokenState] = useState<string | null>(null);
  const [ready, setReady] = useState(false);
  const [error, setError] = useState<string | null>(null);

  // Restore the last persona once, after hydration (localStorage is not available on the server).
  useEffect(() => {
    const stored = window.localStorage.getItem(STORAGE_KEY);
    if (stored) setUsernameState(stored);
  }, []);

  useEffect(() => {
    let cancelled = false;
    setReady(false);
    demoLogin(username)
      .then((res) => {
        if (cancelled) return;
        queryClient.removeQueries(); // nothing cached for one persona may show for another
        setToken(res.token);
        setTokenState(res.token);
        setUser(res.user);
        setError(null);
        setReady(true);
      })
      .catch((e: unknown) => {
        if (cancelled) return;
        if (username !== DEFAULT_PERSONA) {
          window.localStorage.removeItem(STORAGE_KEY);
          setUsernameState(DEFAULT_PERSONA);
          return;
        }
        setError(e instanceof Error ? e.message : "Sign-in failed");
      });
    return () => {
      cancelled = true;
    };
  }, [username, queryClient]);

  const setUsername = useCallback((u: string) => {
    window.localStorage.setItem(STORAGE_KEY, u);
    setUsernameState(u);
  }, []);

  const value = useMemo<AuthState>(
    () => ({ username, user, token, ready, error, setUsername }),
    [username, user, token, ready, error, setUsername],
  );
  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>;
}

export function useAuth(): AuthState {
  const ctx = useContext(AuthContext);
  if (!ctx) throw new Error("useAuth must be used inside AuthProvider");
  return ctx;
}

export function canUpload(user: Persona | null): boolean {
  return Boolean(user?.roles.includes("uploader"));
}
export function isAdmin(user: Persona | null): boolean {
  return Boolean(user?.roles.includes("admin"));
}
