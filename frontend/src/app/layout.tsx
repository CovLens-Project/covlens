import type { ReactNode } from "react";
import { AppShell } from "../components/ui";
import "../styles/global.css";

export const metadata = {
  title: "CovLens",
  description: "계약·약정 모니터링 AI Agent",
};

export default function RootLayout({ children }: { children: ReactNode }) {
  return (
    <html lang="ko">
      <body>
        <AppShell>{children}</AppShell>
      </body>
    </html>
  );
}
