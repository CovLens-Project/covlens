"use client";

import type { components } from "@covlens/contracts";
import { useEffect, useState, useSyncExternalStore } from "react";

export type User = components["schemas"]["UserOut"];
export type Session = { token: string; user: User };

// 02 §8: the token lives in memory and sessionStorage only (never localStorage or cookies).
const STORAGE_KEY = "covlens.session";

let memory: Session | null = null;
let loaded = false;
const listeners = new Set<() => void>();

function isSession(value: unknown): value is Session {
  if (typeof value !== "object" || value === null) return false;
  const v = value as { token?: unknown; user?: unknown };
  return typeof v.token === "string" && typeof v.user === "object" && v.user !== null;
}

function load(): void {
  if (loaded) return;
  loaded = true;
  if (typeof window === "undefined") return;
  const raw = window.sessionStorage.getItem(STORAGE_KEY);
  if (raw === null) return;
  try {
    const parsed: unknown = JSON.parse(raw);
    if (isSession(parsed)) {
      memory = parsed;
      return;
    }
  } catch {
    // A corrupt entry is dropped below; the user simply logs in again.
  }
  window.sessionStorage.removeItem(STORAGE_KEY);
}

function emit(): void {
  listeners.forEach((fn) => fn());
}

export function getSession(): Session | null {
  load();
  return memory;
}

export function getToken(): string | null {
  return getSession()?.token ?? null;
}

export function setSession(session: Session): void {
  loaded = true;
  memory = session;
  window.sessionStorage.setItem(STORAGE_KEY, JSON.stringify(session));
  emit();
}

export function clearSession(): void {
  loaded = true;
  memory = null;
  if (typeof window !== "undefined") window.sessionStorage.removeItem(STORAGE_KEY);
  emit();
}

// Why the last protected call logged the user out; the login screen shows it once.
let logoutReason: string | null = null;

export function setLogoutReason(code: string): void {
  logoutReason = code;
}

export function takeLogoutReason(): string | null {
  const code = logoutReason;
  logoutReason = null;
  return code;
}

// Test helper: forget the in-memory copy so the next read goes to sessionStorage again.
export function resetAuthForTests(): void {
  memory = null;
  loaded = false;
  logoutReason = null;
  listeners.clear();
}

function subscribe(fn: () => void): () => void {
  listeners.add(fn);
  return () => {
    listeners.delete(fn);
  };
}

// `ready` stays false until after hydration so a guard never redirects on the server snapshot.
export function useSession(): { session: Session | null; ready: boolean } {
  const session = useSyncExternalStore(subscribe, getSession, () => null);
  const [ready, setReady] = useState(false);
  useEffect(() => setReady(true), []);
  return { session, ready };
}
