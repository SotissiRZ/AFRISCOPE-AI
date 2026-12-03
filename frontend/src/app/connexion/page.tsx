"use client";

import { useState, type FormEvent } from "react";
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
      <form className="panel" method="post" onSubmit={submit}>
        <h1>AfriScope AI</h1>
        <p className="muted">Connectez-vous à l&apos;espace de votre entreprise.</p>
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
