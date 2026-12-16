import type { ReactNode } from "react";

export const metadata = {
  title: "CovLens",
  description: "계약·약정 모니터링 AI Agent",
};

export default function RootLayout({ children }: { children: ReactNode }) {
  return (
    <html lang="ko">
      <body>{children}</body>
    </html>
  );
}
