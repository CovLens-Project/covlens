"use client";

import { useRouter } from "next/navigation";
import { useEffect, type ReactNode } from "react";
import { AppShell } from "../../components/ui";
import { clearSession, useSession } from "../../lib/auth";

// Client guard (02 §8: the token is client-side only). Real enforcement is the API's 401.
export default function AppLayout({ children }: { children: ReactNode }) {
  const router = useRouter();
  const { session, ready } = useSession();

  useEffect(() => {
    if (ready && session === null) router.replace("/login");
  }, [ready, session, router]);

  if (session === null) return null;
  return (
    <AppShell
      user={{ displayName: session.user.display_name, role: session.user.role }}
      onLogout={clearSession}
    >
      {children}
    </AppShell>
  );
}
