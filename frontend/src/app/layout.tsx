import type { Metadata, Viewport } from "next";
import type { ReactNode } from "react";
import "@fontsource-variable/hanken-grotesk";
import "@fontsource-variable/sora";
import "./globals.css";

export const metadata: Metadata = {
  title: "AfriScope AI",
  description: "L'intelligence opérationnelle des entreprises africaines",
};
export const viewport: Viewport = { themeColor: "#031c17", colorScheme: "dark" };

export default function RootLayout({ children }: { children: ReactNode }) {
  return (
    <html lang="fr">
      <body>{children}</body>
    </html>
  );
}
