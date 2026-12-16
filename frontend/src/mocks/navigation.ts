// Test stand-in for next/navigation: the URL query is real state, so tests can assert on it.
import { useSyncExternalStore } from "react";

let search = new URLSearchParams();
let path = "/";
let params: Record<string, string> = {};
const listeners = new Set<() => void>();

function emit(): void {
  listeners.forEach((fn) => fn());
}

export function resetNavigation(url = "/", routeParams: Record<string, string> = {}): void {
  const [p, q = ""] = url.split("?");
  path = p ?? "/";
  search = new URLSearchParams(q);
  params = routeParams;
  emit();
}

export function currentPath(): string {
  return path;
}

export function currentQuery(): string {
  return search.toString();
}

function apply(url: string): void {
  const [p, q = ""] = url.split("?");
  path = p === "" || p === undefined ? path : p;
  search = new URLSearchParams(q);
  emit();
}

export const router = {
  push: (url: string) => apply(url),
  replace: (url: string) => apply(url),
};

function subscribe(fn: () => void): () => void {
  listeners.add(fn);
  return () => {
    listeners.delete(fn);
  };
}

export function useRouter() {
  return router;
}
export function usePathname(): string {
  return useSyncExternalStore(subscribe, () => path, () => path);
}
export function useSearchParams(): URLSearchParams {
  return useSyncExternalStore(subscribe, () => search, () => search);
}
export function useParams(): Record<string, string> {
  return params;
}
