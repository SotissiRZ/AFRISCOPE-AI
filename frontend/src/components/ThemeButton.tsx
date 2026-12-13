"use client";

import { Icon } from "@/components/Icon";

/** Thème clair ou sombre, retenu par le navigateur (lu au chargement dans layout.tsx). */
export function ThemeButton() {
  function toggle() {
    const theme = document.documentElement.dataset.theme === "light" ? "dark" : "light";
    document.documentElement.dataset.theme = theme;
    try {
      localStorage.setItem("theme", theme);
    } catch {
      // Stockage refusé par le navigateur : le choix vaut pour cette page seulement.
    }
  }
  return (
    <button className="theme" onClick={toggle} aria-label="Changer de thème, clair ou sombre" title="Thème clair ou sombre">
      <Icon name="theme" />
    </button>
  );
}
