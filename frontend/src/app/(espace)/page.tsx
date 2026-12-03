"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useEffect, useState, type ReactNode } from "react";
import { AfricaMap } from "@/components/AfricaMap";
import { Composer } from "@/components/Composer";
import { canAnalyze, useProfile } from "@/components/Shell";
import { useApi, type BudgetLine, type BudgetTable } from "@/lib/api";
import { documentUrl, formatAmount, formatSigned } from "@/lib/labels";

const ORDER = ["défavorable", "favorable", "conforme au budget"];
const bySeverity = (a: BudgetLine, b: BudgetLine) =>
  ORDER.indexOf(a.assessment) - ORDER.indexOf(b.assessment) || Math.abs(b.percent ?? 0) - Math.abs(a.percent ?? 0);

export default function OverviewPage() {
  const router = useRouter();
  const allowed = canAnalyze(useProfile());
  const { data: tables, error } = useApi<BudgetTable[]>(allowed ? "/analytics/budget" : null);
  const [selected, setSelected] = useState(0);

  useEffect(() => {
    if (!allowed) router.replace("/assistant");
  }, [allowed, router]);

  if (!allowed) return null;
  if (error) return <main><p className="notice bad" role="alert">{error.message}</p></main>;
  if (!tables) return <main><p className="muted" role="status">Chargement…</p></main>;
  const table = tables[selected];
  if (!table) {
    return (
      <main>
        <Hero title="Vos écarts budgétaires apparaîtront ici">
          <Link href="/documents">Importez un rapport financier</Link> contenant un tableau qui compare budget et réalisé.
        </Hero>
      </main>
    );
  }

  const lines = table.lines.toSorted(bySeverity);
  const unfavorable = lines.filter((line) => line.assessment === "défavorable");
  const worst = unfavorable[0];
  const issues = lines.flatMap((line) => line.issues.map((issue) => `${line.label} : ${issue}`));
  return (
    <main>
      <Hero
        title={
          unfavorable.length === 0
            ? "Aucun poste en écart défavorable"
            : `${unfavorable.length} poste${unfavorable.length > 1 ? "s" : ""} sur ${lines.length} en écart défavorable`
        }
      >
        {worst?.percent ? `Le plus marqué : ${worst.label}, ${formatSigned(worst.percent)} % par rapport au budget.` : null}
      </Hero>
      <section className="panel">
        <div className="title">
          <h2>{table.actual_column} comparé à {table.budget_column}</h2>
          <p className="legend small">
            <span><i className="good" /> Favorable</span>
            <span><i className="bad" /> Défavorable</span>
          </p>
          {tables.length > 1 ? (
            <select aria-label="Tableau analysé" value={selected} onChange={(e) => setSelected(Number(e.target.value))}>
              {tables.map((item, index) => (
                <option key={item.id} value={index}>{item.filename}, {item.actual_column}</option>
              ))}
            </select>
          ) : null}
        </div>
        <Variances lines={lines} />
        <p className="muted small">
          Source :{" "}
          <a href={documentUrl(table.document_id, table.page)} target="_blank" rel="noreferrer">
            {table.filename}{table.page ? `, page ${table.page}` : ""}
          </a>. Montants dans l&apos;unité du document. Un dépassement est favorable pour un produit ou un résultat,
          défavorable pour une charge.
        </p>
      </section>
      {issues.length + table.unreadable.length > 0 ? (
        <section className="notice warn">
          <strong>À confirmer dans le document</strong>
          <ul>
            {issues.map((issue) => <li key={issue}>{issue}</li>)}
            {table.unreadable.map((label) => <li key={label}>{label} : montant illisible</li>)}
          </ul>
        </section>
      ) : null}
    </main>
  );
}

function Hero({ title, children }: { title: string; children: ReactNode }) {
  const router = useRouter();
  const { country } = useProfile();
  const [question, setQuestion] = useState("");
  return (
    <section className="hero">
      <div>
        <h1>{title}</h1>
        <p className="lead">{children}</p>
        <Composer value={question} onChange={setQuestion} onSent={({ id }) => router.push(`/assistant?c=${id}`)} />
      </div>
      <AfricaMap country={country} />
    </section>
  );
}

function Variances({ lines }: { lines: BudgetLine[] }) {
  const percents = lines.map((line) => line.percent ?? 0);
  const left = Math.max(0, ...percents.map((value) => -value));
  const total = left + Math.max(0, ...percents) || 1;
  const zero = (left / total) * 100;
  return (
    <table className="variances">
      <thead>
        <tr>
          <th>Poste</th>
          <th>Écart en % du budget</th>
          <th className="num">Budget</th>
          <th className="num">Réalisé</th>
          <th className="num">Écart</th>
        </tr>
      </thead>
      <tbody>
        {lines.map((line) => {
          const percent = line.percent ?? 0;
          const width = (Math.abs(percent) / total) * 100;
          const start = percent < 0 ? { right: `${100 - zero}%` } : { left: `${zero}%` };
          const end = percent < 0 ? { right: `${100 - zero + width}%` } : { left: `${zero + width}%` };
          return (
            <tr key={line.label}>
              <th scope="row">{line.label}</th>
              <td>
                <div className="bar" title={`${line.label} : ${line.assessment}`}>
                  <s style={{ left: `${zero}%` }} />
                  <i
                    className={line.assessment === "favorable" ? "good" : "bad"}
                    data-side={percent < 0 ? "left" : "right"}
                    style={{ width: `${width}%`, ...start }}
                  />
                  <span style={end}>{line.percent === null ? "n. d." : `${formatSigned(percent)} %`}</span>
                  <span className="hidden">{line.assessment}</span>
                </div>
              </td>
              <td className="num">{formatAmount(line.budget)}</td>
              <td className="num">{formatAmount(line.actual)}</td>
              <td className="num">{formatSigned(line.variance)}</td>
            </tr>
          );
        })}
      </tbody>
    </table>
  );
}
