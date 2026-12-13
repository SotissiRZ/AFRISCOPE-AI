"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useEffect, useState } from "react";
import { Composer } from "@/components/Composer";
import { can, canAnalyze, useProfile } from "@/components/Shell";
import { Sales } from "@/components/Sales";
import { Suggestions } from "@/components/Suggestions";
import { Timeline } from "@/components/Timeline";
import { useApi, type BudgetLine, type BudgetTable, type ConversationItem, type Deadline, type DocumentItem, type PendingReport, type SalesTable } from "@/lib/api";
import { documentUrl, formatAmount, formatPercent, formatShort, formatSigned, pageLabel } from "@/lib/labels";
import { decisions, reconcile, type Decision, type Step, type Totals } from "@/lib/pilotage";

export default function OverviewPage() {
  const router = useRouter();
  const profile = useProfile();
  const allowed = canAnalyze(profile);
  const { data: tables, error } = useApi<BudgetTable[]>(allowed ? "/analytics/budget" : null);
  const { data: deadlines } = useApi<Deadline[]>(allowed ? "/analytics/deadlines" : null);
  const { data: sales } = useApi<SalesTable[]>(allowed ? "/analytics/sales" : null);
  const { data: documents } = useApi<DocumentItem[]>(allowed ? "/documents" : null);
  const { data: reports } = useApi<PendingReport[]>(allowed && can(profile, "reports:validate") ? "/reports/pending" : null);
  const [selected, setSelected] = useState(0);

  useEffect(() => {
    if (!allowed) router.replace("/assistant");
  }, [allowed, router]);

  if (!allowed) return null;
  if (error) return <main><p className="notice bad" role="alert">{error.message}</p></main>;
  if (!tables) return <main><p className="muted" role="status">Chargement…</p></main>;
  const table = tables[selected];
  const bridge = table ? reconcile(table.lines) : null;
  const queue = decisions(reports ?? [], deadlines ?? [], documents ?? []);

  return (
    <main>
      {can(profile, "chat:use") ? <Ask /> : null}
      <div className="head">
        <div>
          <h1>{table ? headline(table.lines, bridge?.result) : "Pilotage"}</h1>
          {table ? (
            <p className="muted">
              {table.actual_column} comparé à {table.budget_column}, dans l&apos;unité du document. Source :{" "}
              <a href={documentUrl(table.document_id, table.page)} target="_blank" rel="noreferrer">
                {[table.filename, pageLabel(table.filename, table.page)].filter(Boolean).join(", ")}
              </a>
            </p>
          ) : null}
        </div>
        {tables.length > 1 ? (
          <select aria-label="Tableau analysé" value={selected} onChange={(e) => setSelected(Number(e.target.value))}>
            {tables.map((item, index) => (
              <option key={item.id} value={index}>{item.filename}, {item.actual_column}</option>
            ))}
          </select>
        ) : null}
      </div>
      {bridge ? <Indicators totals={bridge.totals} /> : null}
      <div className="board">
        <div>
          <section className="panel">
            {table ? (
              <>
                <h2>{bridge ? "Du résultat prévu au résultat réalisé" : "Écarts par poste"}</h2>
                <Cascade steps={bridge?.steps ?? table.lines.map(asStep)} />
                <Issues table={table} />
              </>
            ) : (
              <>
                <h2>Résultats</h2>
                <p className="muted">
                  <Link href="/documents">Importez un rapport ou un fichier Excel</Link> dont un tableau a une colonne budget et une
                  colonne réalisé : les indicateurs apparaîtront ici.
                </p>
              </>
            )}
          </section>
          {sales?.length ? <Sales tables={sales} /> : null}
        </div>
        <Queue items={queue} />
      </div>
      {deadlines?.length ? <Timeline contracts={deadlines} /> : null}
    </main>
  );
}

function Ask() {
  const router = useRouter();
  const [question, setQuestion] = useState("");
  const open = ({ id }: ConversationItem) => router.push(`/assistant?c=${id}`);
  return (
    <section className="ask" aria-label="Poser une question">
      <Composer value={question} onChange={setQuestion} onSent={open} placeholder="Que voulez-vous savoir sur votre entreprise ?" />
      <Suggestions onSent={open} />
    </section>
  );
}

function headline(lines: BudgetLine[], result?: BudgetLine): string {
  if (result?.percent) {
    const side = result.percent < 0 ? "sous le" : "au-dessus du";
    return `${result.label} ${formatPercent(Math.abs(result.percent)).replace("+", "")} ${side} budget`;
  }
  const count = lines.filter((line) => line.assessment === "défavorable").length;
  return count ? `${count} poste${count > 1 ? "s" : ""} sur ${lines.length} en écart défavorable` : "Budget tenu sur tous les postes";
}

const asStep = (line: BudgetLine): Step => ({
  label: line.label, from: 0, to: line.income ? line.variance : -line.variance, tone: line.variance === 0 ? "even" : line.assessment === "défavorable" ? "bad" : "good", line,
});

function Indicators({ totals }: { totals: Totals }) {
  const [income, , result] = totals;
  const margin = (key: "budget" | "actual") => Math.round((result[key] / income[key]) * 1000) / 10;
  const points = margin("actual") - margin("budget");
  return (
    <dl className="indicators">
      {totals.map((item) => (
        <div key={item.label}>
          <dt>{item.label}</dt>
          <dd>{formatShort(item.actual)}</dd>
          <p>
            <b className={item.favorable ? "good" : "bad"}>{formatPercent(((item.actual - item.budget) / Math.abs(item.budget)) * 100)}</b>{" "}
            budget {formatShort(item.budget)}
          </p>
          <Gauge budget={item.budget} actual={item.actual} tone={item.favorable ? "good" : "bad"} />
        </div>
      ))}
      <div>
        <dt>Taux de marge</dt>
        <dd>{formatPercent(margin("actual")).replace("+", "")}</dd>
        <p><b className={points >= 0 ? "good" : "bad"}>{formatSigned(Math.round(points * 10) / 10)} pt</b> budget {formatPercent(margin("budget")).replace("+", "")}</p>
        <Gauge budget={margin("budget")} actual={margin("actual")} tone={points >= 0 ? "good" : "bad"} />
      </div>
    </dl>
  );
}

/** Réalisé (barre) face au budget (repère). */
function Gauge({ budget, actual, tone }: { budget: number; actual: number; tone: string }) {
  const full = Math.max(budget, actual, 1) * 1.08;
  return (
    <div className="gauge" aria-hidden="true">
      <i className={tone} style={{ width: `${(Math.max(actual, 0) / full) * 100}%` }} />
      <s style={{ left: `${(Math.max(budget, 0) / full) * 100}%` }} />
    </div>
  );
}

function Cascade({ steps }: { steps: Step[] }) {
  const low = Math.min(0, ...steps.flatMap((step) => [step.from, step.to]));
  const high = Math.max(...steps.flatMap((step) => [step.from, step.to]), 1);
  const at = (value: number) => ((value - low) / (high - low)) * 100;
  return (
    <table className="cascade">
      <thead>
        <tr>
          <th>Poste</th><th>Effet sur le résultat</th><th className="num"><span className="hidden">Montant</span></th>
          <th className="num">Budget</th><th className="num">Réalisé</th><th className="num">Écart</th>
        </tr>
      </thead>
      <tbody>
        {steps.map(({ label, from, to, tone, line }) => (
          <tr key={label} className={tone}>
            <th scope="row">{label}</th>
            <td>
              <div className="bar" title={line?.assessment}>
                <i className={tone} style={{ left: `${at(Math.min(from, to))}%`, width: `${Math.abs(at(to) - at(from))}%` }} />
              </div>
            </td>
            <td className="num effect">{line ? formatSigned(to - from) : formatAmount(to)}</td>
            <td className="num">{line ? formatAmount(line.budget) : null}</td>
            <td className="num">{line ? formatAmount(line.actual) : null}</td>
            <td className="num">{line ? (line.percent === null ? "n. d." : formatPercent(line.percent)) : null}</td>
          </tr>
        ))}
      </tbody>
    </table>
  );
}

function Issues({ table }: { table: BudgetTable }) {
  const issues = [
    ...(table.scanned ? ["Document numérisé : un chiffre a pu être mal lu"] : []),
    ...table.lines.flatMap((line) => line.issues.map((issue) => `${line.label} : ${issue}`)),
    ...table.unreadable.map((label) => `${label} : montant illisible`),
  ];
  if (!issues.length) return null;
  return (
    <div className="notice warn">
      <strong>À confirmer dans le document</strong>
      <ul>{issues.map((issue) => <li key={issue}>{issue}</li>)}</ul>
    </div>
  );
}

function Queue({ items }: { items: Decision[] }) {
  return (
    <section className="panel queue">
      <h2>À décider {items.length ? <span className="count">{items.length}</span> : null}</h2>
      {items.length === 0 ? <p className="muted">Rien n&apos;attend votre décision.</p> : null}
      <ul>
        {items.map((item) => (
          <li key={item.key}>
            <Link href={item.href} target={item.external ? "_blank" : undefined} prefetch={item.external ? false : undefined}>
              <i className={`dot ${item.tone}`} aria-hidden="true" />
              <strong>{item.title}</strong>
              <span className="muted">{item.detail}</span>
            </Link>
          </li>
        ))}
      </ul>
    </section>
  );
}
