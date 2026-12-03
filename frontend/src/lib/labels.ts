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

export const AUDIT_ACTIONS: Record<string, string> = {
  "auth.login": "Connexion",
  "auth.login_failed": "Connexion refusée",
  "auth.password_changed": "Mot de passe changé",
  "chat.question": "Question à l'assistant",
  "department.created": "Département créé",
  "document.deleted": "Document supprimé",
  "document.failed": "Échec d'indexation",
  "document.indexed": "Document indexé",
  "document.opened": "Document consulté",
  "document.rejected": "Import refusé",
  "document.updated": "Document mis à jour",
  "document.uploaded": "Document importé",
  "organization.updated": "Fiche entreprise modifiée",
  "report.exported": "Rapport téléchargé",
  "report.rejected": "Rapport rejeté",
  "report.validated": "Rapport validé",
  "source.created": "Base de données connectée",
  "source.deleted": "Base de données déconnectée",
  "user.created": "Compte créé",
  "user.password_reset": "Mot de passe réinitialisé",
  "user.updated": "Compte modifié",
};

const date = new Intl.DateTimeFormat("fr-FR", { dateStyle: "medium", timeStyle: "short" });
const amount = new Intl.NumberFormat("fr-FR");
const signed = new Intl.NumberFormat("fr-FR", { signDisplay: "exceptZero" });

const day = new Intl.DateTimeFormat("fr-FR", { dateStyle: "medium" });
const short = new Intl.NumberFormat("fr-FR", { notation: "compact", maximumSignificantDigits: 4 });
const percent = new Intl.NumberFormat("fr-FR", { signDisplay: "exceptZero", maximumFractionDigits: 1 });

/** Date sans heure, au fuseau local (new Date("2026-01-31") serait lue en UTC). */
export function localDate(value: string): Date {
  const [year, month, dayOfMonth] = value.split("-").map(Number);
  return new Date(year, month - 1, dayOfMonth);
}
export function daysUntil(value: string): number {
  const now = new Date();
  return Math.round((Number(localDate(value)) - Number(new Date(now.getFullYear(), now.getMonth(), now.getDate()))) / 86_400_000);
}
export const formatDay = (value: string) => day.format(localDate(value));
export const fold = (text: string) => text.normalize("NFD").replace(/[\u0300-\u036f]/g, "").toLowerCase().trim();
export const formatSize = (bytes: number | null) =>
  bytes === null ? "" : bytes < 1_000_000 ? `${Math.max(1, Math.round(bytes / 1000))} Ko` : `${short.format(Math.round(bytes / 100_000) / 10)} Mo`;

export const formatDate = (value: string) => date.format(new Date(value));
// Espace fine trop serrée dans les tableaux : espace insécable normale.
const spaced = (text: string) => text.replaceAll("\u202f", "\u00a0");
export const formatAmount = (value: number) => spaced(amount.format(value));
export const formatShort = (value: number) => spaced(short.format(value));
export const formatPercent = (value: number) => `${percent.format(value)}\u00a0%`;
export const formatSigned = (value: number) => spaced(signed.format(value));

/** Ni montant ni ponctuation française coupés en fin de ligne. */
export const typeset = (text: string) =>
  text.replace(/([0-9]) (?=[0-9]{3})/g, "$1\u00a0").replace(/ (?=[%;:?!»])/g, "\u00a0").replace(/« /g, "«\u00a0");

/** « page 2 », « feuille 1 », ou rien pour un format sans pages. */
export function pageLabel(filename: string, page: number | null): string {
  if (!page) return "";
  if (/\.pdf$/i.test(filename)) return `page ${page}`;
  return /\.xlsx$/i.test(filename) ? `feuille ${page}` : "";
}
export const documentUrl = (id: string, page?: number | null) =>
  `/api/documents/${id}/file${page ? `#page=${page}` : ""}`;
