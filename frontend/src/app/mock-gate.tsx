"use client";

import { useEffect, useState, type ReactNode } from "react";
import { isMockMode } from "../lib/mock-mode";

// Holds children back until the worker is up so the first API call is never sent to a missing backend.
export function MockGate({ children }: { children: ReactNode }) {
  const [ready, setReady] = useState(!isMockMode());
  useEffect(() => {
    let cancelled = false;
    // Webpack only drops the import() when it sits inside an `=== "enabled"` branch.
    if (process.env.NEXT_PUBLIC_API_MOCKING === "enabled") {
      void import("../mocks/start-browser")
        .then((m) => m.startBrowserMocks())
        .then(
          () => {
            if (!cancelled) setReady(true);
          },
          (err: unknown) => {
            // Render anyway: a failed worker must show as failing API calls, not a blank page.
            console.error("mock service worker failed to start", err);
            if (!cancelled) setReady(true);
          },
        );
    }
    return () => {
      cancelled = true;
    };
  }, []);
  return ready ? <>{children}</> : null;
}
