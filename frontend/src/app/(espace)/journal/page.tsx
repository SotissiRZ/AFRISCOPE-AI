"use client";

import { useState } from "react";
import { useApi, type AuditEntry } from "@/lib/api";
import { AUDIT_ACTIONS, fold, formatDate } from "@/lib/labels";

const ALERTS = ["auth.login_failed", "document.failed", "document.rejected", "document.deleted", "report.rejected", "user.password_reset"];

export default function JournalPage() {
  const { data: entries, error } = useApi<AuditEntry[]>("/audit");
  const [search, setSearch] = useState("");
  const shown = entries?.filter((entry) => fold(`${AUDIT_ACTIONS[entry.action] ?? entry.action} ${entry.email ?? ""}`).includes(fold(search)));
  return (
    <main>
      <div className="head">
        <h1>Journal d&apos;audit</h1>
        <input type="search" aria-label="Filtrer le journal" placeholder="Filtrer par action ou compte" value={search} onChange={(e) => setSearch(e.target.value)} />
      </div>
      {error ? <p className="notice bad" role="alert">{error.message}</p> : null}
      {shown?.length === 0 ? <p className="muted">Aucune opération à afficher.</p> : null}
      {shown?.length ? (
        <section className="panel scroll">
          <table>
            <thead><tr><th>Date</th><th>Opération</th><th>Compte</th></tr></thead>
            <tbody>
              {shown.map((entry) => (
                <tr key={entry.id}>
                  <td>{formatDate(entry.timestamp)}</td>
                  <td><i className={`dot ${ALERTS.includes(entry.action) ? "warn" : ""}`} aria-hidden="true" />{AUDIT_ACTIONS[entry.action] ?? entry.action}</td>
                  <td>{entry.email ?? <span className="muted">Compte non identifié</span>}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </section>
      ) : null}
    </main>
  );
}
