"use client";

import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { useState, type ReactNode } from "react";
import { MockGate } from "./mock-gate";

export function Providers({ children }: { children: ReactNode }) {
  // 401 is handled by the api client (clears the session); retrying would only repeat it.
  const [client] = useState(() => new QueryClient({ defaultOptions: { queries: { retry: false } } }));
  return <QueryClientProvider client={client}>
      <MockGate>{children}</MockGate>
    </QueryClientProvider>;
}
