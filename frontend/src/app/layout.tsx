import type { ReactNode } from "react";
import { labelFor } from "../components/ui/labels";
import "../styles/global.css";
import { Providers } from "./providers";

export const metadata = {
  title: labelFor("shell", "brand"),
  description: labelFor("shell", "tagline"),
};

export default function RootLayout({ children }: { children: ReactNode }) {
  return (
    <html lang="ko">
      <body>
        <Providers>{children}</Providers>
      </body>
    </html>
  );
}
