import type { Metadata, Viewport } from "next";
import type { ReactNode } from "react";
import "@fontsource-variable/archivo/wdth.css";
import "./globals.css";

export const metadata: Metadata = {
  title: "AfriScope AI",
  description: "L'intelligence opérationnelle des entreprises africaines",
};
export const viewport: Viewport = { colorScheme: "dark light" };

// Avant le premier affichage, pour éviter un éclair sombre en thème clair.
const THEME = 'try{document.documentElement.dataset.theme=localStorage.getItem("theme")==="light"?"light":"dark"}catch{}';

export default function RootLayout({ children }: { children: ReactNode }) {
  return (
    <html lang="fr" suppressHydrationWarning>
      <head><script dangerouslySetInnerHTML={{ __html: THEME }} /></head>
      <body>{children}</body>
    </html>
  );
}
