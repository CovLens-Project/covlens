"use client";

import { useEffect, useState } from "react";
import { isMockMode } from "../../lib/mock-mode";
import styles from "./MockAccounts.module.css";
import { labelFor } from "./labels";

type Accounts = { emails: string[]; password: string };

// Values come from the mock handlers (single source); the import is guarded so it stays out of non-mock bundles.
export function MockAccounts() {
  const [accounts, setAccounts] = useState<Accounts | null>(null);
  useEffect(() => {
    let cancelled = false;
    // Webpack only drops the import() when it sits inside an `=== "enabled"` branch.
    if (process.env.NEXT_PUBLIC_API_MOCKING === "enabled") {
      void import("../../mocks/handlers").then((m) => {
        if (!cancelled) setAccounts({ emails: Object.values(m.MOCK_USERS).map((u) => u.email), password: m.MOCK_PASSWORD });
      });
    }
    return () => {
      cancelled = true;
    };
  }, []);
  if (!isMockMode() || accounts === null) return null;
  return (
    <div className={styles.accounts}>
      <strong>{labelFor("mock_mode", "accounts_title")}</strong>
      <ul>
        {accounts.emails.map((email) => (
          <li key={email}>{email}</li>
        ))}
      </ul>
      <p>
        {labelFor("mock_mode", "accounts_password")}: {accounts.password}
      </p>
    </div>
  );
}
