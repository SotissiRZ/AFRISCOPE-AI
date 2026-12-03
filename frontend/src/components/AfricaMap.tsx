"use client";

import { useEffect, useRef } from "react";
import { AFRICA } from "@/lib/africa";

const COLUMNS = 59;
const ROWS = 52;
const REVEAL_MS = 1500;
const ALIASES: Record<string, string> = { rdc: "CD", "republique democratique du congo": "CD", congo: "CG" };

const fold = (text: string) =>
  text.normalize("NFD").replace(/[^a-z ]/gi, (c) => (/['’-]/.test(c) ? " " : "")).toLowerCase().trim();

function countryCode(name: string | null | undefined): string | undefined {
  if (!name) return undefined;
  const wanted = fold(name);
  const names = new Intl.DisplayNames("fr", { type: "region" });
  return ALIASES[wanted] ?? Object.keys(AFRICA).find((code) => fold(names.of(code) ?? "") === wanted);
}

type Dot = { x: number; y: number; code: string };
const DOTS: Dot[] = Object.entries(AFRICA).flatMap(([code, values]) =>
  values.flatMap((value, i) => (i % 2 ? [] : [{ code, x: value / 2 + 0.75, y: values[i + 1] * 0.866 + 0.75 }])),
);

/** L'Afrique en points ; des ondes partent du pays de l'entreprise. Une seule animation, à
 *  l'ouverture : le processeur est réservé au modèle de langage. */
export function AfricaMap({ country }: { country?: string | null }) {
  const ref = useRef<HTMLCanvasElement>(null);

  useEffect(() => {
    const canvas = ref.current;
    const context = canvas?.getContext("2d");
    if (!canvas || !context) return;
    const style = getComputedStyle(canvas);
    const cool = style.getPropertyValue("--accent");
    const hot = style.getPropertyValue("--copper");
    const code = countryCode(country);
    const home = DOTS.filter((dot) => dot.code === (code ?? "CF"));
    const cx = home.reduce((sum, dot) => sum + dot.x, 0) / home.length;
    const cy = home.reduce((sum, dot) => sum + dot.y, 0) / home.length;
    const still = matchMedia("(prefers-reduced-motion: reduce)").matches;
    const start = performance.now();
    let frame = 0;

    const draw = () => {
      const progress = still ? 1 : Math.min((performance.now() - start) / REVEAL_MS, 1);
      const front = (1 - (1 - progress) ** 2) * 62;
      const ratio = devicePixelRatio || 1;
      const { clientWidth: width, clientHeight: height } = canvas;
      canvas.width = width * ratio;
      canvas.height = height * ratio;
      const cell = Math.min(width / COLUMNS, height / ROWS);
      context.scale(ratio, ratio);
      context.translate((width - cell * COLUMNS) / 2, (height - cell * ROWS) / 2);
      for (const dot of DOTS) {
        const distance = Math.hypot(dot.x - cx, dot.y - cy);
        if (distance > front) continue;
        const own = dot.code === code;
        const wave = own ? 1 : ((1 + Math.cos(distance * 0.8)) / 2) ** 1.4;
        const edge = progress < 1 ? Math.max(0, 1 - (front - distance) / 5) : 0;
        context.globalAlpha = own ? 1 : Math.min(1, 0.22 + 0.6 * wave + edge);
        context.fillStyle = own ? hot : cool;
        context.beginPath();
        context.arc(dot.x * cell, dot.y * cell, cell * (own ? 0.46 : 0.13 + 0.27 * wave + 0.1 * edge), 0, 7);
        context.fill();
      }
      if (progress < 1) frame = requestAnimationFrame(draw);
    };

    const observer = new ResizeObserver(() => {
      cancelAnimationFrame(frame);
      draw();
    });
    observer.observe(canvas);
    return () => {
      observer.disconnect();
      cancelAnimationFrame(frame);
    };
  }, [country]);

  return <canvas ref={ref} className="africa" aria-hidden="true" />;
}
