import useSWR from "swr";

export class ApiError extends Error {
  constructor(
    readonly status: number,
    message: string,
  ) {
    super(message);
  }
}

type Options = { method?: string; json?: unknown; form?: FormData };

export async function api<T>(path: string, { method, json, form }: Options = {}): Promise<T> {
  let response: Response;
  try {
    response = await fetch(`/api${path}`, {
      method: method ?? (json || form ? "POST" : "GET"),
      headers: json ? { "Content-Type": "application/json" } : undefined,
      body: form ?? (json ? JSON.stringify(json) : undefined),
    });
  } catch {
    throw new ApiError(0, "Le serveur ne répond pas. Vérifiez qu'il est démarré.");
  }
  const text = await response.text();
  if (response.ok) return (text ? JSON.parse(text) : undefined) as T;
  let detail: unknown;
  try {
    detail = JSON.parse(text).detail;
  } catch {
    // Réponse non JSON : message générique ci-dessous.
  }
  throw new ApiError(response.status, typeof detail === "string" ? detail : "Demande refusée par le serveur.");
}

export function useApi<T>(path: string | null, refresh?: (data: T | undefined) => number) {
  return useSWR<T, ApiError>(path, (key: string) => api<T>(key), {
    // Nouvelle fonction à chaque rendu : SWR ne relance un minuteur arrêté que si elle change.
    refreshInterval: refresh && ((data) => refresh(data)),
    dedupingInterval: 500,
    shouldRetryOnError: (error) => error.status === 0,
  });
}

export function errorMessage(error: unknown): string {
  return error instanceof Error ? error.message : "Une erreur est survenue.";
}

export type Profile = {
  id: string;
  email: string;
  role: string;
  organization: string;
  country: string | null;
  department_id: string | null;
  permissions: string[];
  must_change_password: boolean;
};

export type Company = { name: string; country: string | null; industry: string | null };
export type DataSource = { id: string; kind: string; host: string; database: string; username: string; tables: string[] };
export type Department = { id: string; name: string };
export type Account = { id: string; email: string; role: string; status: string; department_id: string | null };

export type DocumentItem = {
  id: string;
  filename: string;
  classification: string;
  department_id: string | null;
  status: string;
  error: string | null;
  size_bytes: number | null;
  created_at: string;
};

export type Statement = { text: string; sources: number[]; verified: boolean; issues: string[] };
export type Citation = {
  number: number;
  document_id: string;
  filename: string;
  page_start: number | null;
  section_title: string | null;
};
export type Message = {
  id: string;
  role: string;
  content: string;
  citations: Citation[];
  details: {
    status?: string;
    understood?: string;
    reason?: string;
    facts?: Statement[];
    deductions?: Statement[];
    contradictions?: string[];
    missing_information?: string[];
    warnings?: string[];
  };
  created_at: string;
};
export type ConversationItem = { id: string; title: string | null; created_at: string };
export type Conversation = ConversationItem & { messages: Message[]; pending: boolean };

export type PendingReport = {
  execution_id: string;
  title: string;
  markdown: string;
  unverified_facts: number;
  created_at: string;
};
export type ReportItem = {
  id: string;
  title: string | null;
  status: string;
  comment: string | null;
  validated_at: string | null;
};

export type BudgetLine = {
  label: string;
  budget: number;
  actual: number;
  variance: number;
  percent: number | null;
  assessment: string;
  income: boolean;
  issues: string[];
};
export type BudgetTable = {
  id: string;
  document_id: string;
  filename: string;
  page: number | null;
  budget_column: string;
  actual_column: string;
  lines: BudgetLine[];
  unreadable: string[];
  scanned: boolean;
};
export type SalesPeriod = { start: string; end: string; total: number; change: number | null; year_change: number | null };
export type SalesTable = {
  document_id: string;
  filename: string;
  amount_column: string;
  until: string;
  month: SalesPeriod;
  year: SalesPeriod;
  months: { month: string; total: number; complete: boolean }[];
  groups: Record<string, { name: string; total: number; share: number }[]>;
  unreadable: number;
  cancelled: number;
};
export type Deadline = {
  label: string;
  subject: string | null;
  due: string;
  notice_by: string | null;
  amount: number | null;
  document_id: string;
  filename: string;
  page: number | null;
  scanned: boolean;
};

export type ServiceStatus = { model: string; model_ready: boolean };
export type AuditEntry = { id: string; action: string; email: string | null; timestamp: string };
