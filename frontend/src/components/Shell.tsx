"use client";

import Link from "next/link";
import { usePathname, useRouter } from "next/navigation";
import { createContext, useContext, useEffect, type ReactNode } from "react";
import { CommandBar } from "@/components/CommandBar";
import { Icon, type IconName } from "@/components/Icon";
import { Logo } from "@/components/Logo";
import { PasswordForm } from "@/components/PasswordForm";
import { ThemeButton } from "@/components/ThemeButton";
import { api, useApi, type PendingReport, type Profile, type ServiceStatus } from "@/lib/api";
import { ROLES } from "@/lib/labels";

const ProfileContext = createContext<Profile | null>(null);

export function useProfile(): Profile {
  const profile = useContext(ProfileContext);
  if (!profile) throw new Error("useProfile doit être utilisé dans l'espace connecté.");
  return profile;
}

/** Masque ce que l'utilisateur ne peut pas faire ; le serveur vérifie de toute façon. */
export const can = (profile: Profile, ...permissions: string[]) =>
  permissions.some((permission) => profile.permissions.includes(permission));

export const canAnalyze = (profile: Profile) =>
  can(profile, "analytics:organization") || (can(profile, "analytics:department") && profile.department_id !== null);

const PAGES: { href: string; label: string; icon: IconName; visible: (profile: Profile) => boolean }[] = [
  { href: "/", label: "Pilotage", icon: "overview", visible: canAnalyze },
  { href: "/assistant", label: "Assistant", icon: "assistant", visible: (p) => can(p, "chat:use") },
  { href: "/documents", label: "Documents", icon: "documents", visible: (p) => can(p, "documents:read") },
  { href: "/rapports", label: "Rapports", icon: "reports", visible: (p) => can(p, "reports:create", "reports:validate") },
  { href: "/entreprise", label: "Entreprise", icon: "company", visible: (p) => can(p, "organization:manage") },
  { href: "/comptes", label: "Comptes", icon: "accounts", visible: (p) => can(p, "users:manage") },
  { href: "/journal", label: "Journal", icon: "journal", visible: (p) => can(p, "audit:read") },
];

async function logout() {
  await api("/auth/logout", { method: "POST" });
  window.location.assign("/connexion");
}

export function Shell({ children }: { children: ReactNode }) {
  const router = useRouter();
  const pathname = usePathname();
  const { data: profile, error } = useApi<Profile>("/auth/me");
  const signedOut = error?.status === 401;
  const ready = profile !== undefined && !signedOut && !profile.must_change_password;
  const { data: pending } = useApi<PendingReport[]>(
    ready && can(profile, "reports:validate") ? "/reports/pending" : null,
    () => 30_000,
  );

  useEffect(() => {
    if (signedOut) router.replace("/connexion");
  }, [signedOut, router]);

  if (signedOut || !profile) {
    return <p className="loading" role="status">{error && !signedOut ? error.message : "Chargement…"}</p>;
  }
  if (profile.must_change_password) return <PasswordForm />;

  const current = pathname.replace(/[/]$/, "") || "/";
  const pages = PAGES.filter((page) => page.visible(profile));
  return (
    <ProfileContext value={profile}>
      <div className="shell">
        <div className="topbar">
          <p className="brand"><Logo size={30} /> AfriScope</p>
          <CommandBar pages={pages} />
          <ModelStatus />
          <ThemeButton />
          <details className="account">
            <summary aria-label="Mon compte">{profile.email.slice(0, 2).toUpperCase()}</summary>
            <div>
              <strong>{profile.email}</strong>
              <span className="muted">{ROLES[profile.role] ?? profile.role}</span>
              <button onClick={logout}><Icon name="logout" /> Déconnexion</button>
            </div>
          </details>
        </div>
        <aside>
          <p className="company"><strong>{profile.organization}</strong> <span className="muted">{profile.country}</span></p>
          <nav aria-label="Navigation principale">
            {pages.map((page) => (
              <Link key={page.href} href={page.href} aria-current={page.href === current ? "page" : undefined}>
                <Icon name={page.icon} />
                <span>{page.label}</span>
                {page.href === "/rapports" && pending?.length ? (
                  <b className="count" aria-label={`${pending.length} à valider`}>{pending.length}</b>
                ) : null}
              </Link>
            ))}
          </nav>
          <p className="muted foot">Documents et réponses restent sur le serveur de votre entreprise.</p>
        </aside>
        {children}
      </div>
    </ProfileContext>
  );
}

function ModelStatus() {
  const { data } = useApi<ServiceStatus>("/status", () => 60_000);
  if (!data) return <span className="state" />;
  return (
    <span className="state" role="status" title={data.model_ready ? data.model : "Démarrez Ollama sur le serveur"}>
      <i className={`dot ${data.model_ready ? "ok" : "bad"}`} aria-hidden="true" />
      {data.model_ready ? "Assistant disponible" : "Assistant arrêté"}
    </span>
  );
}
