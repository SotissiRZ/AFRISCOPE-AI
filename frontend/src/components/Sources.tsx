"use client";

import Link from "next/link";
import { useState, type FormEvent } from "react";
import { Icon } from "@/components/Icon";
import { PasswordInput } from "@/components/PasswordInput";
import { api, errorMessage, useApi, type DataSource, type Department } from "@/lib/api";
import { CLASSIFICATIONS } from "@/lib/labels";

const KINDS: Record<string, { label: string; port: number }> = {
  sqlserver: { label: "SQL Server (Sage…)", port: 1433 },
  mysql: { label: "MySQL ou MariaDB", port: 3306 },
  postgresql: { label: "PostgreSQL (Odoo…)", port: 5432 },
};

/** Connexions aux bases de l'entreprise ; chaque table importée devient un document. */
export function Sources({ departments }: { departments: Department[] }) {
  const { data: sources, mutate } = useApi<DataSource[]>("/sources");
  const [adding, setAdding] = useState(false);
  const [kind, setKind] = useState("sqlserver");
  const [busy, setBusy] = useState(false);
  const [failure, setFailure] = useState("");

  async function create(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const data = Object.fromEntries(new FormData(event.currentTarget));
    setBusy(true);
    setFailure("");
    try {
      await api("/sources", { json: { ...data, port: data.port ? Number(data.port) : null } });
      setAdding(false);
      await mutate();
    } catch (reason) {
      setFailure(errorMessage(reason));
    }
    setBusy(false);
  }

  return (
    <section className="panel">
      <div className="head">
        <div>
          <h2>Bases de données</h2>
          <p className="muted">
            Importez des tables de votre logiciel de gestion, en lecture seule. Elles rejoignent vos{" "}
            <Link href="/documents">documents</Link>.
          </p>
        </div>
        <button aria-expanded={adding} onClick={() => setAdding(!adding)}>
          {adding ? "Annuler" : <><Icon name="plus" /> Connecter une base</>}
        </button>
      </div>
      {adding ? (
        <form className="row source" onSubmit={create}>
          <div>
            <label htmlFor="kind">Type de base</label>
            <select id="kind" name="kind" value={kind} onChange={(event) => setKind(event.target.value)}>
              {Object.entries(KINDS).map(([key, { label }]) => <option key={key} value={key}>{label}</option>)}
            </select>
          </div>
          <div>
            <label htmlFor="host">Adresse du serveur</label>
            <input id="host" name="host" placeholder="192.168.1.10" required maxLength={200} />
          </div>
          <div>
            <label htmlFor="port">Port</label>
            <input id="port" name="port" type="number" min={1} max={65535} key={kind} defaultValue={KINDS[kind].port} />
          </div>
          <div>
            <label htmlFor="database">Nom de la base</label>
            <input id="database" name="database" required maxLength={128} />
          </div>
          <div>
            <label htmlFor="username">Utilisateur</label>
            <input id="username" name="username" required maxLength={128} autoComplete="off" />
          </div>
          <div>
            <label htmlFor="secret">Mot de passe</label>
            <PasswordInput id="secret" name="password" required maxLength={256} autoComplete="new-password" />
          </div>
          <button className="primary" disabled={busy}>{busy ? "Connexion…" : "Connecter"}</button>
          <p className="muted">Utilisez un compte qui n&apos;a que le droit de lecture. Le mot de passe est enregistré chiffré.</p>
        </form>
      ) : null}
      {failure ? <p className="notice bad" role="alert">{failure}</p> : null}
      {sources?.map((source) => <Source key={source.id} source={source} departments={departments} onChange={mutate} />)}
    </section>
  );
}

function Source({ source, departments, onChange }: { source: DataSource; departments: Department[]; onChange: () => unknown }) {
  const { data: tables, error } = useApi<string[]>(`/sources/${source.id}/tables`);
  const [message, setMessage] = useState<{ text: string; bad?: boolean } | null>(null);
  const [busy, setBusy] = useState(false);

  async function run(action: () => Promise<string>) {
    setBusy(true);
    setMessage(null);
    try {
      setMessage({ text: await action() });
    } catch (reason) {
      setMessage({ text: errorMessage(reason), bad: true });
    }
    setBusy(false);
    onChange();
  }

  const synchronize = (json: object) => api<{ changed: boolean }>(`/sources/${source.id}/tables`, { json });

  function add(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const data = Object.fromEntries(new FormData(event.currentTarget));
    void run(async () => {
      await synchronize({ ...data, department_id: data.department_id || null });
      return `« ${data.name} » importée : elle apparaîtra dans les documents une fois lue.`;
    });
  }

  function refresh() {
    void run(async () => {
      let changed = 0;
      for (const name of source.tables) changed += Number((await synchronize({ name })).changed);
      return changed ? `${changed} table${changed > 1 ? "s" : ""} mise${changed > 1 ? "s" : ""} à jour.` : "Aucun changement.";
    });
  }

  function remove() {
    if (window.confirm(`Oublier la connexion à « ${source.database} » ? Les tables importées restent dans les documents.`)) {
      void run(async () => {
        await api(`/sources/${source.id}`, { method: "DELETE" });
        return "";
      });
    }
  }

  return (
    <div className="source">
      <div className="head">
        <p>
          <i className={`dot ${error ? "bad" : tables ? "ok" : ""}`} aria-hidden="true" />
          <strong>{source.database}</strong>{" "}
          <span className="muted">{KINDS[source.kind]?.label}, {source.host}</span>
        </p>
        {source.tables.length ? <button disabled={busy} onClick={refresh}>Actualiser</button> : null}
        <button disabled={busy} onClick={remove}>Supprimer</button>
      </div>
      {source.tables.length ? <p className="muted">Tables importées : {source.tables.join(", ")}</p> : null}
      {error ? <p className="notice bad" role="alert">{error.message}</p> : null}
      {tables ? (
        <form className="row" onSubmit={add}>
          <div>
            <label htmlFor={`table-${source.id}`}>Table ou vue</label>
            <select id={`table-${source.id}`} name="name" required>
              {tables.filter((name) => !source.tables.includes(name)).map((name) => <option key={name}>{name}</option>)}
            </select>
          </div>
          <div>
            <label htmlFor={`access-${source.id}`}>Accès</label>
            <select id={`access-${source.id}`} name="classification" defaultValue="confidential">
              {["public", "internal", "confidential"].map((key) => <option key={key} value={key}>{CLASSIFICATIONS[key]}</option>)}
            </select>
          </div>
          <div>
            <label htmlFor={`department-${source.id}`}>Département</label>
            <select id={`department-${source.id}`} name="department_id">
              <option value="">Toute l&apos;entreprise</option>
              {departments.map((d) => <option key={d.id} value={d.id}>{d.name}</option>)}
            </select>
          </div>
          <button disabled={busy}>{busy ? "Lecture…" : "Importer"}</button>
        </form>
      ) : null}
      {message?.text ? <p className={message.bad ? "notice bad" : "notice"} role="status">{message.text}</p> : null}
    </div>
  );
}
