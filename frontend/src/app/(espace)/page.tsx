"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useEffect, useState } from "react";
import { canAnalyze, useProfile } from "@/components/Shell";
import { useApi, type BudgetLine, type BudgetTable } from "@/lib/api";
import { documentUrl, formatAmount, formatSigned } from "@/lib/labels";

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
        <h1>Vue d&apos;ensemble</h1>
        <p>
          Aucun tableau comparant budget et réalisé dans vos documents.{" "}
          <Link href="/documents">Importez un rapport financier</Link> pour voir les écarts ici.
        </p>
      </main>
    );
  }

  const unfavorable = table.lines.filter((line) => line.assessment === "défavorable").length;
  const issues = table.lines.flatMap((line) => line.issues.map((issue) => `${line.label} : ${issue}`));
  return (
    <main>
      <div className="title">
        <h1>{unfavorable} poste{unfavorable > 1 ? "s" : ""} sur {table.lines.length} en écart défavorable</h1>
        {tables.length > 1 ? (
          <select aria-label="Tableau analysé" value={selected} onChange={(e) => setSelected(Number(e.target.value))}>
            {tables.map((item, index) => (
              <option key={item.id} value={index}>{item.filename}, {item.actual_column}</option>
            ))}
          </select>
        ) : null}
      </div>
      <p className="muted">
        {table.actual_column} comparé à {table.budget_column}, d&apos;après{" "}
        <a href={documentUrl(table.document_id, table.page)} target="_blank" rel="noreferrer">
          {table.filename}{table.page ? `, page ${table.page}` : ""}
        </a>. Montants dans l&apos;unité du document.
      </p>
      <section className="panel scroll">
        <Variances lines={table.lines} />
      </section>
      <p className="legend small">
        <span><i className="good" /> Favorable</span>
        <span><i className="bad" /> Défavorable</span>
        <span className="muted">Un dépassement est favorable pour un produit ou un résultat, défavorable pour une charge.</span>
      </p>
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

function Variances({ lines }: { lines: BudgetLine[] }) {
  const scale = Math.max(...lines.map((line) => Math.abs(line.percent ?? 0)), 1);
  return (
    <table className="variances">
      <thead>
        <tr>
          <th>Poste</th>
          <th className="num">Budget</th>
          <th className="num">Réalisé</th>
          <th className="num">Écart</th>
          <th className="num">%</th>
          <th>Écart en % du budget</th>
        </tr>
      </thead>
      <tbody>
        {lines.map((line) => {
          const percent = line.percent ?? 0;
          const width = (Math.abs(percent) / scale) * 50;
          return (
            <tr key={line.label}>
              <th scope="row">{line.label}</th>
              <td className="num">{formatAmount(line.budget)}</td>
              <td className="num">{formatAmount(line.actual)}</td>
              <td className="num">{formatSigned(line.variance)}</td>
              <td className="num">{line.percent === null ? "n. d." : `${formatSigned(percent)} %`}</td>
              <td>
                <div className="bar" role="img" aria-label={line.assessment} title={`${line.label} : ${line.assessment}`}>
                  <i
                    className={line.assessment === "favorable" ? "good" : "bad"}
                    data-side={percent < 0 ? "left" : "right"}
                    style={{ width: `${width}%`, [percent < 0 ? "right" : "left"]: "50%" }}
                  />
                </div>
              </td>
            </tr>
          );
        })}
      </tbody>
    </table>
  );
}
