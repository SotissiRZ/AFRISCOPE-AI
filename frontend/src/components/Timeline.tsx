import type { Deadline } from "@/lib/api";
import { daysUntil, documentUrl, formatAmount, formatDay, localDate } from "@/lib/labels";

const month = new Intl.DateTimeFormat("fr-FR", { month: "short", year: "2-digit" });

/** Contrats sur une même échelle de temps : fin du contrat et dernier jour pour le dénoncer. */
export function Timeline({ contracts }: { contracts: Deadline[] }) {
  const today = new Date();
  const times = contracts.flatMap((c) => [localDate(c.due), c.notice_by ? localDate(c.notice_by) : today]);
  const first = new Date(Math.min(...times.map(Number), Number(today)));
  const last = new Date(Math.max(...times.map(Number), Number(today)));
  const start = new Date(first.getFullYear(), first.getMonth(), 1);
  const end = new Date(last.getFullYear(), last.getMonth() + 2, 1);
  const at = (date: Date) => `${((Number(date) - Number(start)) / (Number(end) - Number(start))) * 100}%`;
  const months = (end.getFullYear() - start.getFullYear()) * 12 + end.getMonth() - start.getMonth();
  const step = Math.max(1, Math.ceil(months / 6));
  const ticks = Array.from({ length: Math.ceil(months / step) }, (_, i) => new Date(start.getFullYear(), start.getMonth() + i * step, 1));
  const total = contracts.reduce((sum, c) => sum + (daysUntil(c.due) >= 0 ? (c.amount ?? 0) : 0), 0);

  return (
    <section className="panel timeline">
      <div className="head">
        <h2>Échéances des contrats</h2>
        <p className="legend muted">
          <span><i className="today-mark" /> Aujourd&apos;hui</span>
          <span><i className="notice-mark" /> Dernier jour de préavis</span>
          <span><i className="due-mark" /> Fin du contrat</span>
          {total ? <span>Engagement annuel en cours : <b>{formatAmount(total)}</b></span> : null}
        </p>
      </div>
      <table>
        <thead>
          <tr>
            <th>Contrat</th>
            <th className="num">Par an</th>
            <th className="track">
              <div>{ticks.map((tick) => <span key={Number(tick)} style={{ left: at(tick) }}>{month.format(tick)}</span>)}</div>
            </th>
            <th className="num">Fin</th>
          </tr>
        </thead>
        <tbody>
          {contracts.map((contract) => {
            const due = localDate(contract.due);
            const notice = contract.notice_by ? localDate(contract.notice_by) : null;
            const tone = daysUntil(contract.due) < 0 ? "bad" : daysUntil(contract.due) <= 90 ? "warn" : "";
            return (
              <tr key={contract.label + contract.subject + contract.due}>
                <th scope="row">
                  <a href={documentUrl(contract.document_id, contract.page)} target="_blank" rel="noreferrer">{contract.label}</a>
                  {contract.subject ? <span className="muted"> {contract.subject}</span> : null}
                  {contract.scanned ? <span className="muted"> (numérisé, à vérifier)</span> : null}
                </th>
                <td className="num">{contract.amount === null ? "n. d." : formatAmount(contract.amount)}</td>
                <td className="track">
                  <div>
                    <s style={{ left: at(today) }} />
                    {notice ? (
                      <>
                        <em style={{ left: at(notice), right: `calc(100% - ${at(due)})` }} />
                        <i className="notice-mark" style={{ left: at(notice) }} title={`Préavis avant le ${formatDay(contract.notice_by!)}`} />
                      </>
                    ) : null}
                    <i className={`due-mark ${tone}`} style={{ left: at(due) }} title={`Fin le ${formatDay(contract.due)}`} />
                  </div>
                </td>
                <td className={`num ${tone}`}>{formatDay(contract.due)}</td>
              </tr>
            );
          })}
        </tbody>
      </table>
    </section>
  );
}
