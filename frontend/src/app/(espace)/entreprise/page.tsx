"use client";

import Link from "next/link";
import { useState, type FormEvent } from "react";
import { useSWRConfig } from "swr";
import { api, errorMessage, useApi, type Company, type Department } from "@/lib/api";

export default function CompanyPage() {
  const { mutate } = useSWRConfig();
  const { data: company, error } = useApi<Company>("/organization");
  const { data: departments } = useApi<Department[]>("/departments");
  const [failure, setFailure] = useState("");
  const [saved, setSaved] = useState(false);

  async function run(action: () => Promise<unknown>, ...refresh: string[]) {
    setFailure("");
    setSaved(false);
    try {
      await action();
      await Promise.all(refresh.map((key) => mutate(key)));
      return true;
    } catch (reason) {
      setFailure(errorMessage(reason));
      return false;
    }
  }

  async function save(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const json = Object.fromEntries(new FormData(event.currentTarget));
    setSaved(await run(() => api("/organization", { method: "PUT", json }), "/organization", "/auth/me"));
  }

  async function createDepartment(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const form = event.currentTarget;
    const json = Object.fromEntries(new FormData(form));
    if (await run(() => api("/departments", { json }), "/departments")) form.reset();
  }

  return (
    <main>
      <div className="head"><h1>Entreprise</h1></div>
      {failure || error ? <p className="notice bad" role="alert">{failure || error?.message}</p> : null}
      {company ? (
        <form className="panel row" onSubmit={save} onChange={() => setSaved(false)}>
          <div>
            <label htmlFor="company">Nom de l&apos;entreprise</label>
            <input id="company" name="name" defaultValue={company.name} minLength={2} maxLength={200} required />
          </div>
          <div>
            <label htmlFor="country">Pays</label>
            <input id="country" name="country" defaultValue={company.country ?? ""} maxLength={100} />
          </div>
          <div>
            <label htmlFor="industry">Secteur d&apos;activité</label>
            <input id="industry" name="industry" defaultValue={company.industry ?? ""} maxLength={100} />
          </div>
          <button className="primary">{saved ? "Enregistré" : "Enregistrer"}</button>
        </form>
      ) : null}
      <form className="panel row" onSubmit={createDepartment}>
        <div>
          <h2>Départements</h2>
          <p className="muted">{departments?.map((d) => d.name).join(", ") || "Aucun département."}</p>
        </div>
        <div>
          <label htmlFor="name">Nouveau département</label>
          <input id="name" name="name" minLength={2} maxLength={100} required />
        </div>
        <button>Ajouter</button>
      </form>
      <section className="panel">
        <h2>Données de l&apos;entreprise</h2>
        <p className="muted">
          L&apos;assistant et le pilotage lisent les fichiers importés dans <Link href="/documents">Documents</Link> : PDF, Word,
          Excel, CSV et texte. Aucune base de données externe n&apos;est connectée.
        </p>
      </section>
    </main>
  );
}
