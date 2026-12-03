import type { NextConfig } from "next";
import { PHASE_DEVELOPMENT_SERVER } from "next/constants";

// Production : fichiers statiques servis par FastAPI (une seule origine, aucun serveur Node).
// Développement : « npm run dev » relaie /api vers FastAPI.
export default function config(phase: string): NextConfig {
  if (phase === PHASE_DEVELOPMENT_SERVER) {
    return {
      rewrites: async () => [{ source: "/api/:path*", destination: "http://127.0.0.1:8000/api/:path*" }],
    };
  }
  return { output: "export", trailingSlash: true };
}
