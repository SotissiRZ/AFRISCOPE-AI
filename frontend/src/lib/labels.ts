export const ROLES: Record<string, string> = {
  organization_admin: "Administrateur",
  executive: "Direction générale",
  department_manager: "Responsable de département",
  employee: "Collaborateur",
  platform_admin: "Administrateur plateforme",
};

export const CLASSIFICATIONS: Record<string, string> = {
  public: "Public",
  internal: "Interne",
  confidential: "Confidentiel",
  restricted: "Restreint",
};

export const DOCUMENT_STATUS: Record<string, string> = {
  received: "En attente",
  processing: "Indexation en cours",
  indexed: "Prêt",
  error: "Erreur",
};

export const ACCOUNT_STATUS: Record<string, string> = {
  invited: "Mot de passe à changer",
  active: "Actif",
  disabled: "Désactivé",
};

const date = new Intl.DateTimeFormat("fr-FR", { dateStyle: "medium", timeStyle: "short" });
const amount = new Intl.NumberFormat("fr-FR");
const signed = new Intl.NumberFormat("fr-FR", { signDisplay: "exceptZero" });

export const formatDate = (value: string) => date.format(new Date(value));
export const formatAmount = (value: number) => amount.format(value);
export const formatSigned = (value: number) => signed.format(value);

export const documentUrl = (id: string, page?: number | null) =>
  `/api/documents/${id}/file${page ? `#page=${page}` : ""}`;
