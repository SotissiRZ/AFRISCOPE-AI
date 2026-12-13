"use client";

import { useState, type FormEvent } from "react";
import { useSWRConfig } from "swr";
import { AfricaMap } from "@/components/AfricaMap";
import { PasswordInput } from "@/components/PasswordInput";
import { api, errorMessage, type Profile } from "@/lib/api";

export function PasswordForm() {
  const { mutate } = useSWRConfig();
  const [error, setError] = useState("");

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const form = new FormData(event.currentTarget);
    if (form.get("new") !== form.get("confirm")) {
      setError("Les deux nouveaux mots de passe sont différents.");
      return;
    }
    try {
      const profile = await api<Profile>("/auth/password", {
        json: { current: form.get("current"), new: form.get("new") },
      });
      await mutate("/auth/me", profile, { revalidate: false });
    } catch (reason) {
      setError(errorMessage(reason));
    }
  }

  return (
    <main className="login">
      <section><AfricaMap /></section>
      <form method="post" onSubmit={submit}>
        <h1>Choisissez votre mot de passe</h1>
        <p className="muted">Le mot de passe provisoire ne sert qu&apos;une fois. 12 caractères au moins.</p>
        <label htmlFor="current">Mot de passe provisoire</label>
        <PasswordInput id="current" name="current" autoComplete="current-password" required />
        <label htmlFor="new">Nouveau mot de passe</label>
        <PasswordInput id="new" name="new" autoComplete="new-password" minLength={12} required />
        <label htmlFor="confirm">Confirmez le nouveau mot de passe</label>
        <PasswordInput id="confirm" name="confirm" autoComplete="new-password" minLength={12} required />
        {error ? <p className="notice bad" role="alert">{error}</p> : null}
        <button className="primary">Enregistrer</button>
      </form>
    </main>
  );
}
