"use client";

import { useState, type FormEvent } from "react";
import { AfricaMap } from "@/components/AfricaMap";
import { Logo } from "@/components/Logo";
import { api, errorMessage } from "@/lib/api";

export default function LoginPage() {
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const form = new FormData(event.currentTarget);
    setBusy(true);
    setError("");
    try {
      await api("/auth/login", { json: { email: form.get("email"), password: form.get("password") } });
      // Rechargement complet : aucune donnée d'un compte précédent ne reste en mémoire.
      window.location.assign("/");
    } catch (reason) {
      setError(errorMessage(reason));
      setBusy(false);
    }
  }

  return (
    <main className="login">
      <AfricaMap />
      <form method="post" onSubmit={submit}>
        <p className="brand"><Logo size={56} /> AfriScope</p>
        <h1>L&apos;intelligence opérationnelle des entreprises africaines</h1>
        <label htmlFor="email">Adresse e-mail</label>
        <input id="email" name="email" type="email" autoComplete="username" required autoFocus />
        <label htmlFor="password">Mot de passe</label>
        <input id="password" name="password" type="password" autoComplete="current-password" required />
        {error ? <p className="notice bad" role="alert">{error}</p> : null}
        <button className="primary" disabled={busy}>{busy ? "Connexion…" : "Se connecter"}</button>
        <p className="muted small">Mot de passe oublié ? Votre administrateur peut en générer un nouveau.</p>
      </form>
    </main>
  );
}
