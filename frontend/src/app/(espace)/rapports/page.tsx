"use client";

import { useState } from "react";
import { useSWRConfig } from "swr";
import { Markdown } from "@/components/Markdown";
import { can, useProfile } from "@/components/Shell";
import { api, errorMessage, useApi, type PendingReport, type ReportItem } from "@/lib/api";
import { formatDate } from "@/lib/labels";

export default function ReportsPage() {
  const validates = can(useProfile(), "reports:validate");
  const { data: pending } = useApi<PendingReport[]>(validates ? "/reports/pending" : null);
  const { data: reports, error } = useApi<ReportItem[]>("/reports");
  const [opened, setOpened] = useState<string | null>(null);

  return (
    <main>
      <h1>Rapports</h1>
      {validates ? (
        <section>
          <h2>À valider</h2>
          {pending?.length === 0 ? <p className="muted">Aucun rapport en attente.</p> : null}
          {pending?.map((draft) => <Draft key={draft.execution_id} draft={draft} />)}
        </section>
      ) : null}
      <section>
        <h2>Décisions</h2>
        {error ? <p className="notice bad" role="alert">{error.message}</p> : null}
        {reports?.length === 0 ? (
          <p className="muted">
            Aucun rapport. Demandez à l&apos;assistant de rédiger une note : elle apparaîtra ici après validation.
          </p>
        ) : null}
        {reports?.map((report) => {
          const validated = report.status === "validated";
          const open = opened === report.id;
          return (
            <article key={report.id} className="panel">
              <div className="title">
                <h3>{report.title}</h3>
                <span className={`chip ${validated ? "" : "bad"}`}>{validated ? "Validé" : "Rejeté"}</span>
                {validated ? (
                  <button aria-expanded={open} onClick={() => setOpened(open ? null : report.id)}>
                    {open ? "Fermer" : "Lire"}
                  </button>
                ) : null}
              </div>
              <p className="muted small">
                {report.validated_at ? formatDate(report.validated_at) : null}
                {report.comment ? ` : ${report.comment}` : null}
              </p>
              {open ? <Content id={report.id} /> : null}
            </article>
          );
        })}
      </section>
    </main>
  );
}

function Content({ id }: { id: string }) {
  const { data, error } = useApi<{ markdown: string }>(`/reports/${id}`);
  if (error) return <p className="notice bad" role="alert">{error.message}</p>;
  return data ? <Markdown text={data.markdown} /> : <p className="muted">Chargement…</p>;
}

function Draft({ draft }: { draft: PendingReport }) {
  const { mutate } = useSWRConfig();
  const [comment, setComment] = useState("");
  const [failure, setFailure] = useState("");
  const [busy, setBusy] = useState(false);

  async function decide(approve: boolean) {
    setBusy(true);
    setFailure("");
    try {
      await api(`/reports/pending/${draft.execution_id}`, { json: { approve, comment: comment || null } });
    } catch (reason) {
      setFailure(errorMessage(reason));
      setBusy(false);
      return;
    }
    await Promise.all([mutate("/reports"), mutate("/reports/pending")]);
  }

  return (
    <article className="panel">
      <p className="muted small">Demandé le {formatDate(draft.created_at)}</p>
      {draft.unverified_facts > 0 ? (
        <p className="notice warn">
          {draft.unverified_facts} élément(s) factuel(s) non vérifié(s) : à contrôler avant de valider.
        </p>
      ) : null}
      <Markdown text={draft.markdown} />
      <label htmlFor={draft.execution_id}>Commentaire (facultatif)</label>
      <textarea
        id={draft.execution_id}
        rows={2}
        maxLength={2000}
        value={comment}
        onChange={(event) => setComment(event.target.value)}
      />
      {failure ? <p className="notice bad" role="alert">{failure}</p> : null}
      <div className="buttons">
        <button className="primary" disabled={busy} onClick={() => decide(true)}>Valider le rapport</button>
        <button disabled={busy} onClick={() => decide(false)}>Rejeter</button>
      </div>
    </article>
  );
}
