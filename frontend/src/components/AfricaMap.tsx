"use client";

import { useEffect, useRef } from "react";
import { AFRICA } from "@/lib/africa";

const COLUMNS = 59;
const ROWS = 52;
const REVEAL_MS = 1500;
const CENTER = [32, 24]; // Centrafrique
const DOTS = AFRICA.flatMap((value, i) => (i % 2 ? [] : [{ x: value / 2 + 0.75, y: AFRICA[i + 1] * 0.866 + 0.75 }]));

/** L'Afrique en points, parcourue d'ondes. Une seule animation, à l'ouverture : le processeur
 *  est réservé au modèle de langage. */
export function AfricaMap() {
  const ref = useRef<HTMLCanvasElement>(null);

  useEffect(() => {
    const canvas = ref.current;
    const context = canvas?.getContext("2d");
    if (!canvas || !context) return;
    const color = getComputedStyle(canvas).getPropertyValue("--accent");
    const [cx, cy] = CENTER;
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
        const wave = ((1 + Math.cos(distance * 0.8)) / 2) ** 1.4;
        const edge = progress < 1 ? Math.max(0, 1 - (front - distance) / 5) : 0;
        context.globalAlpha = Math.min(1, 0.22 + 0.6 * wave + edge);
        context.fillStyle = color;
        context.beginPath();
        context.arc(dot.x * cell, dot.y * cell, cell * (0.13 + 0.27 * wave + 0.1 * edge), 0, 7);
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
  }, []);

  return <canvas ref={ref} className="africa" aria-hidden="true" />;
}
