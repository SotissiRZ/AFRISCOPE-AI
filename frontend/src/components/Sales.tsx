import { useState } from "react";
import type { SalesPeriod, SalesTable } from "@/lib/api";
import { documentUrl, formatAmount, formatDay, formatPercent, formatShort, localDate } from "@/lib/labels";

const short = new Intl.DateTimeFormat("fr-FR", { month: "short" });
const long = new Intl.DateTimeFormat("fr-FR", { month: "long", year: "numeric" });
const name = (month: string) => long.format(localDate(month));

/** Ventes lues dans un fichier importé : dernier mois, douze mois, classements. */
export function Sales({ tables }: { tables: SalesTable[] }) {
  const [selected, setSelected] = useState(0);
  const [group, setGroup] = useState("");
  const table = tables[selected] ?? tables[0];
  const groups = Object.keys(table.groups);
  const label = groups.includes(group) ? group : groups[0];
  const left = [
    table.unreadable ? `${table.unreadable} ligne(s) sans date ou montant valable` : "",
    table.cancelled ? `${table.cancelled} vente(s) annulée(s) ou remboursée(s)` : "",
  ].filter(Boolean);

  return (
    <section className="panel sales">
      <div className="head">
        <div>
          <h2>Ventes</h2>
          <p className="muted">
            « {table.amount_column} », jusqu&apos;au {formatDay(table.until)}. Source :{" "}
            <a href={documentUrl(table.document_id)} target="_blank" rel="noreferrer">{table.filename}</a>
          </p>
        </div>
        {tables.length > 1 ? (
          <select aria-label="Fichier de ventes" value={selected} onChange={(e) => setSelected(Number(e.target.value))}>
            {tables.map((item, index) => <option key={item.document_id} value={index}>{item.filename}</option>)}
          </select>
        ) : null}
      </div>
      <div className="split">
        <div>
          <dl>
            <Figure title={name(table.month.start)} period={table.month} previous="sur un mois" />
            <Figure title={`${table.months.filter((m) => m.month <= table.year.end).length} derniers mois`} period={table.year} previous="sur un an" />
          </dl>
          <Columns table={table} />
        </div>
        {label ? (
          <div>
            <div className="head">
              <h3>Classement sur ces mois</h3>
              <select aria-label="Classer par" value={label} onChange={(e) => setGroup(e.target.value)}>
                {groups.map((item) => <option key={item} value={item}>Par {item}</option>)}
              </select>
            </div>
            <table>
              <tbody>
                {table.groups[label].map((row) => (
                  <tr key={row.name}>
                    <th scope="row">
                      {row.name}
                      <div className="gauge" aria-hidden="true"><i className="total" style={{ width: `${Math.max(row.share, 0)}%` }} /></div>
                    </th>
                    <td className="num">{formatAmount(row.total)}</td>
                    <td className="num muted">{formatPercent(row.share).replace("+", "")}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        ) : null}
      </div>
      {left.length ? <p className="muted">Non comptées : {left.join(", ")}.</p> : null}
    </section>
  );
}

function Figure({ title, period, previous }: { title: string; period: SalesPeriod; previous: string }) {
  const changes = [{ value: period.change, label: previous }, { value: period.year_change, label: "sur un an" }];
  return (
    <div>
      <dt>{title}</dt>
      <dd>{formatShort(period.total)}</dd>
      <p className="muted">
        {changes.map(({ value, label }, index) =>
          value !== null && changes.findIndex((item) => item.label === label) === index ? (
            <span key={label}><b className={value >= 0 ? "good" : "bad"}>{formatPercent(value)}</b> {label} </span>
          ) : null,
        )}
      </p>
    </div>
  );
}

function Columns({ table }: { table: SalesTable }) {
  const high = Math.max(...table.months.map((item) => item.total), 1);
  return (
    <ol className="columns" aria-label="Ventes par mois">
      {table.months.map(({ month, total, complete }) => (
        <li key={month} tabIndex={0} className={month === table.month.start ? "current" : complete ? "" : "partial"}>
          <span className="tip">{name(month)}<b>{formatAmount(total)}</b>{complete ? "" : "Mois incomplet"}</span>
          <i style={{ height: `calc((100% - 26px) * ${Math.max(total, 0) / high})` }} />
          <small aria-hidden="true">{short.format(localDate(month))}</small>
        </li>
      ))}
    </ol>
  );
}
