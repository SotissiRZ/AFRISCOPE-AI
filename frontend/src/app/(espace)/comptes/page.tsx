"use client";

import { useState, type FormEvent } from "react";
import { useProfile } from "@/components/Shell";
import { api, errorMessage, useApi, type Account, type Department } from "@/lib/api";
import { ACCOUNT_STATUS, ROLES } from "@/lib/labels";

const ASSIGNABLE = Object.entries(ROLES).filter(([key]) => key !== "platform_admin");

export default function AccountsPage() {
  const me = useProfile();
  const { data: accounts, error, mutate } = useApi<Account[]>("/users");
  const { data: departments, mutate: reloadDepartments } = useApi<Department[]>("/departments");
  const [failure, setFailure] = useState("");
  const [secret, setSecret] = useState<{ email: string; password: string } | null>(null);

  async function run(action: () => Promise<unknown>) {
    setFailure("");
    try {
      await action();
      await mutate();
    } catch (reason) {
      setFailure(errorMessage(reason));
    }
  }

  function create(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const form = event.currentTarget;
    const data = new FormData(form);
    const email = String(data.get("email"));
    void run(async () => {
      const { password } = await api<{ password: string }>("/users", {
        json: { email, role: data.get("role"), department_id: data.get("department_id") || null },
      });
      setSecret({ email, password });
      form.reset();
    });
  }

  function createDepartment(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const form = event.currentTarget;
    void run(async () => {
      await api("/departments", { json: { name: new FormData(form).get("name") } });
      form.reset();
      await reloadDepartments();
    });
  }

  const change = (id: string, json: object) => run(() => api(`/users/${id}`, { method: "PATCH", json }));

  function resetPassword(account: Account) {
    if (!window.confirm(`Générer un nouveau mot de passe pour ${account.email} ? Ses sessions seront fermées.`)) return;
    void run(async () => {
      const { password } = await api<{ password: string }>(`/users/${account.id}/password`, { method: "POST" });
      setSecret({ email: account.email, password });
    });
  }

  const departmentOptions = (
    <>
      <option value="">Aucun</option>
      {departments?.map((d) => <option key={d.id} value={d.id}>{d.name}</option>)}
    </>
  );
  const roleOptions = ASSIGNABLE.map(([key, label]) => <option key={key} value={key}>{label}</option>);

  return (
    <main>
      <h1>Comptes</h1>
      <form className="panel row" onSubmit={create}>
        <div>
          <label htmlFor="email">Adresse e-mail</label>
          <input id="email" name="email" type="email" required />
        </div>
        <div>
          <label htmlFor="role">Rôle</label>
          <select id="role" name="role" defaultValue="employee">{roleOptions}</select>
        </div>
        <div>
          <label htmlFor="department">Département</label>
          <select id="department" name="department_id">{departmentOptions}</select>
        </div>
        <button className="primary">Créer le compte</button>
      </form>
      {secret ? (
        <p className="notice warn" role="status">
          Mot de passe provisoire de {secret.email} : <code>{secret.password}</code>. Transmettez-le à la personne :
          il ne sera plus affiché.
        </p>
      ) : null}
      {failure || error ? <p className="notice bad" role="alert">{failure || error?.message}</p> : null}
      <section className="panel scroll">
        <table>
          <thead>
            <tr>
              <th>Compte</th><th>Rôle</th><th>Département</th><th>État</th>
              <th><span className="hidden">Actions</span></th>
            </tr>
          </thead>
          <tbody>
            {accounts?.map((account) => {
              const locked = account.id === me.id || account.role === "platform_admin";
              const disabled = account.status === "disabled";
              return (
                <tr key={account.id}>
                  <th scope="row">{account.email}</th>
                  <td>
                    {locked ? ROLES[account.role] : (
                      <select
                        aria-label={`Rôle de ${account.email}`}
                        value={account.role}
                        onChange={(event) => change(account.id, { role: event.target.value })}
                      >
                        {roleOptions}
                      </select>
                    )}
                  </td>
                  <td>
                    {locked ? (departments?.find((d) => d.id === account.department_id)?.name ?? "Aucun") : (
                      <select
                        aria-label={`Département de ${account.email}`}
                        value={account.department_id ?? ""}
                        onChange={(event) => change(account.id, { department_id: event.target.value || null })}
                      >
                        {departmentOptions}
                      </select>
                    )}
                  </td>
                  <td><span className={`chip ${disabled ? "bad" : ""}`}>{ACCOUNT_STATUS[account.status]}</span></td>
                  <td className="actions">
                    {locked ? null : (
                      <>
                        <button title="Générer un nouveau mot de passe" onClick={() => resetPassword(account)}>Réinitialiser</button>
                        <button onClick={() => change(account.id, { disabled: !disabled })}>
                          {disabled ? "Réactiver" : "Désactiver"}
                        </button>
                      </>
                    )}
                  </td>
                </tr>
              );
            })}
          </tbody>
        </table>
      </section>
      <h2>Départements</h2>
      <p>{departments?.map((d) => d.name).join(", ") || "Aucun département."}</p>
      <form className="panel row" onSubmit={createDepartment}>
        <div>
          <label htmlFor="name">Nouveau département</label>
          <input id="name" name="name" minLength={2} maxLength={100} required />
        </div>
        <button>Ajouter</button>
      </form>
    </main>
  );
}
