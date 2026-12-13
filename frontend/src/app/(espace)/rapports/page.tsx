"use client";

import { useState, type ReactNode } from "react";
import { useSWRConfig } from "swr";
import { Icon } from "@/components/Icon";
import { Logo } from "@/components/Logo";
import { Markdown } from "@/components/Markdown";
import { can, useProfile } from "@/components/Shell";
import { api, errorMessage, useApi, type PendingReport, type ReportItem } from "@/lib/api";
import { formatDate } from "@/lib/labels";

export default function ReportsPage() {
  const validates = can(useProfile(), "reports:validate");
  const { data: pending } = useApi<PendingReport[]>(validates ? "/reports/pending" : null);
  const { data: reports, error } = useApi<ReportItem[]>("/reports");
  const [chosen, setChosen] = useState<string | null>(null);
  const drafts = [...(pending ?? [])].sort((a, b) => b.created_at.localeCompare(a.created_at));
  const decided = reports ?? [];
  const ids = [...drafts.map((d) => d.execution_id), ...decided.map((r) => r.id)];
  const current = chosen && ids.includes(chosen) ? chosen : ids[0];
  const draft = drafts.find((item) => item.execution_id === current);
  const report = decided.find((item) => item.id === current);

  const entry = (id: string, title: string | null, detail: string, tone: string, label: string) => (
    <button key={id} className="item" aria-current={id === current ? "true" : undefined} onClick={() => setChosen(id)}>
      <span className="name">{title}</span>
      <span className="muted"><i className={`dot ${tone}`} aria-hidden="true" />{label}, {detail}</span>
    </button>
  );
  return (
    <main className="reports">
      <section className="conversations" aria-label="Rapports">
        <h1>Rapports</h1>
        {error ? <p className="notice bad" role="alert">{error.message}</p> : null}
        {drafts.map((d) => entry(d.execution_id, d.title, formatDate(d.created_at), "warn", "À valider"))}
        {decided.map((r) => {
          const validated = r.status === "validated";
          return entry(r.id, r.title, r.validated_at ? formatDate(r.validated_at) : "", validated ? "ok" : "bad", validated ? "Validé" : "Rejeté");
        })}
        {reports && (pending || !validates) && ids.length === 0 ? (
          <p className="muted">Demandez à l&apos;assistant de rédiger une note : elle apparaîtra ici pour validation.</p>
        ) : null}
      </section>
      <section className="desk">
        {draft ? <Draft key={draft.execution_id} draft={draft} onDecided={setChosen} /> : null}
        {report ? <Decided key={report.id} report={report} /> : null}
      </section>
    </main>
  );
}

function Paper({ children }: { children: ReactNode }) {
  const { organization, country } = useProfile();
  return (
    <article className="paper">
      <header><strong>{organization}</strong><span>{country}</span><Logo size={26} /></header>
      {children}
    </article>
  );
}

function Decided({ report }: { report: ReportItem }) {
  const validated = report.status === "validated";
  const { data, error } = useApi<{ markdown: string }>(validated ? `/reports/${report.id}` : null);
  return (
    <>
      <div className="head">
        <p>{validated ? "Validé" : "Rejeté"}{report.comment ? ` : « ${report.comment} »` : ""}</p>
        {data ? (
          <>
            <a className="button" href={`/api/reports/${report.id}/export?format=docx`}><Icon name="download" /> Word</a>
            <a className="button" href={`/api/reports/${report.id}/export?format=xlsx`}><Icon name="download" /> Excel</a>
            <button onClick={() => window.print()}><Icon name="print" /> PDF ou impression</button>
          </>
        ) : null}
      </div>
      {error ? <p className="notice bad" role="alert">{error.message}</p> : null}
      {data ? <Paper><Markdown text={data.markdown} /></Paper> : null}
      {validated ? null : <p className="muted">Un rapport rejeté n&apos;est pas conservé.</p>}
    </>
  );
}

function Draft({ draft, onDecided }: { draft: PendingReport; onDecided: (id: string | null) => void }) {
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
    // La liste commence par la dernière décision : on reste sur ce rapport, prêt à télécharger.
    const [reports] = await Promise.all([mutate<ReportItem[]>("/reports"), mutate("/reports/pending")]);
    onDecided(reports?.[0]?.id ?? null);
  }

  return (
    <>
      <div className="panel row">
        <div>
          <label htmlFor="comment">Commentaire (facultatif)</label>
          <input id="comment" maxLength={2000} value={comment} onChange={(event) => setComment(event.target.value)} />
        </div>
        <button disabled={busy} onClick={() => decide(false)}>Rejeter</button>
        <button className="primary" disabled={busy} onClick={() => decide(true)}>Valider le rapport</button>
      </div>
      {failure ? <p className="notice bad" role="alert">{failure}</p> : null}
      {draft.unverified_facts > 0 ? (
        <p className="notice warn">{draft.unverified_facts} élément(s) factuel(s) non vérifié(s) : à contrôler avant de valider.</p>
      ) : null}
      <Paper><Markdown text={draft.markdown} /></Paper>
    </>
  );
}
