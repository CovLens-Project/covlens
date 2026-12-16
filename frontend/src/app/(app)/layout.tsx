"use client";

import { useQuery } from "@tanstack/react-query";
import { useRouter } from "next/navigation";
import { useEffect, type ReactNode } from "react";
import { AppShell } from "../../components/ui";
import { labelFor } from "../../components/ui/labels";
import { api } from "../../lib/api";
import { fill } from "../../lib/format";
import { clearSession, useSession } from "../../lib/auth";

// Client guard (02 §8: the token is client-side only). Real enforcement is the API's 401.
export default function AppLayout({ children }: { children: ReactNode }) {
  const router = useRouter();
  const { session, ready } = useSession();

  // Open follow-ups (overdue included) drive the 검토 업무 pill and the bell (wireframe v3 inboxItems).
  const open = useQuery({
    queryKey: ["follow-ups", { status: "open" }],
    queryFn: () => api.get("/v1/follow-ups", { query: { status: "open", limit: 1 } }),
    enabled: session !== null,
  });
  const count = open.data?.total ?? 0;

  useEffect(() => {
    if (ready && session === null) router.replace("/login");
  }, [ready, session, router]);

  if (session === null) return null;
  return (
    <AppShell
      user={{ displayName: session.user.display_name, role: session.user.role }}
      onLogout={clearSession}
      counts={{ reviews: { count, label: fill(labelFor("inbox", "nav_count"), { count }) } }}
      alerts={{ href: "/reviews", label: fill(labelFor("inbox", "bell"), { count }) }}
    >
      {children}
    </AppShell>
  );
}
