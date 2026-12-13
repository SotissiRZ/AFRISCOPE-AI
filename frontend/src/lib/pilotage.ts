import type { BudgetLine, Deadline, DocumentItem, PendingReport } from "@/lib/api";
import { daysUntil, documentUrl, formatDay } from "@/lib/labels";

export type Totals = { label: string; budget: number; actual: number; favorable: boolean }[];
export type Step = { label: string; from: number; to: number; tone: "total" | "good" | "bad" | "even"; line?: BudgetLine };

const RESULT = /^(résultat|bénéfice|excédent)/i;
const sum = (lines: BudgetLine[], key: "budget" | "actual") => lines.reduce((total, line) => total + line[key], 0);

/** Passage du résultat prévu au résultat réalisé. Nul si les postes ne s'additionnent pas
 *  exactement jusqu'au résultat écrit dans le document : mieux vaut rien qu'un faux total. */
export function reconcile(lines: BudgetLine[]): { result: BudgetLine; totals: Totals; steps: Step[] } | null {
  const result = lines.findLast((line) => RESULT.test(line.label));
  if (!result) return null;
  const parts = lines.filter((line) => line !== result);
  const income = parts.filter((line) => line.income);
  const costs = parts.filter((line) => !line.income);
  const matches = (key: "budget" | "actual") => Math.abs(sum(income, key) - sum(costs, key) - result[key]) < 1;
  if (!income.length || !costs.length || !matches("budget") || !matches("actual")) return null;

  let level = result.budget;
  const steps: Step[] = [{ label: "Résultat prévu", from: 0, to: level, tone: "total" }];
  for (const line of parts) {
    const from = level;
    level += line.income ? line.variance : -line.variance;
    steps.push({ label: line.label, from, to: level, tone: level === from ? "even" : level < from ? "bad" : "good", line });
  }
  steps.push({ label: "Résultat réalisé", from: 0, to: result.actual, tone: "total" });

  const total = (label: string, group: BudgetLine[], higherIsBetter: boolean) => {
    const [budget, actual] = [sum(group, "budget"), sum(group, "actual")];
    return { label, budget, actual, favorable: actual === budget || actual > budget === higherIsBetter };
  };
  return {
    result,
    steps,
    totals: [
      total(income.length === 1 ? income[0].label : "Produits", income, true),
      total("Charges", costs, false),
      total(result.label, [result], true),
    ],
  };
}

export type Decision = { key: string; title: string; detail: string; tone: "bad" | "warn" | ""; href: string; external?: boolean };
const HORIZON_DAYS = 90;

/** Ce qui attend une décision, du plus urgent au moins urgent. */
export function decisions(reports: PendingReport[], deadlines: Deadline[], documents: DocumentItem[]): Decision[] {
  const contracts = deadlines.flatMap((contract): (Decision & { order: number })[] => {
    const due = daysUntil(contract.due);
    const notice = contract.notice_by ? daysUntil(contract.notice_by) : null;
    const base = { key: contract.label + contract.subject + contract.due, href: documentUrl(contract.document_id, contract.page), external: true };
    if (notice !== null && notice >= 0 && notice <= HORIZON_DAYS) {
      return [{ ...base, order: notice, tone: "warn", title: `${contract.label} : renouveler ou dénoncer`,
        detail: `Préavis à donner avant le ${formatDay(contract.notice_by!)}, dans ${notice} j` }];
    }
    if (due >= 0 && due <= HORIZON_DAYS) {
      return [{ ...base, order: due, tone: "warn", title: `${contract.label} : fin de contrat`,
        detail: `Le ${formatDay(contract.due)}, dans ${due} j${notice !== null ? ". Préavis dépassé" : ""}` }];
    }
    if (due < 0) {
      return [{ ...base, order: 1000 - due, tone: "bad", title: `${contract.label} : échéance passée`,
        detail: `Depuis le ${formatDay(contract.due)}. Renouvellement à confirmer` }];
    }
    return [];
  });
  return [
    ...(reports.length ? [{
      key: "reports", title: reports.length > 1 ? `${reports.length} rapports à valider` : "Rapport à valider",
      detail: [...new Set(reports.map((report) => report.title))].join(", "), tone: "" as const, href: "/rapports",
    }] : []),
    ...contracts.sort((a, b) => a.order - b.order),
    ...documents.filter((doc) => doc.status === "error").map((doc): Decision => ({
      key: doc.id, title: "Document non indexé", detail: doc.filename, tone: "bad", href: "/documents",
    })),
  ];
}
