"use client";

import Link from "next/link";
import { usePathname, useRouter } from "next/navigation";
import { createContext, useContext, useEffect, type ReactNode } from "react";
import { PasswordForm } from "@/components/PasswordForm";
import { api, useApi, type PendingReport, type Profile } from "@/lib/api";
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

const PAGES = [
  { href: "/", label: "Vue d'ensemble", visible: canAnalyze },
  { href: "/assistant", label: "Assistant", visible: (p: Profile) => can(p, "chat:use") },
  { href: "/documents", label: "Documents", visible: (p: Profile) => can(p, "documents:read") },
  { href: "/rapports", label: "Rapports", visible: (p: Profile) => can(p, "reports:create", "reports:validate") },
  { href: "/comptes", label: "Comptes", visible: (p: Profile) => can(p, "users:manage") },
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
  return (
    <ProfileContext value={profile}>
      <div className="shell">
        <aside>
          <p className="brand">AfriScope AI</p>
          <nav aria-label="Navigation principale">
            {PAGES.filter((page) => page.visible(profile)).map((page) => (
              <Link key={page.href} href={page.href} aria-current={page.href === current ? "page" : undefined}>
                {page.label}
                {page.href === "/rapports" && pending?.length ? (
                  <span className="count" aria-label={`${pending.length} à valider`}>{pending.length}</span>
                ) : null}
              </Link>
            ))}
          </nav>
        </aside>
        <div className="content">
          <header>
            <div>
              <strong>{profile.organization}</strong>
              <span className="muted small">Traitement local, aucun envoi externe</span>
            </div>
            <div className="user">
              <span>{profile.email}</span>
              <span className="muted small">{ROLES[profile.role] ?? profile.role}</span>
            </div>
            <button onClick={logout}>Déconnexion</button>
          </header>
          {children}
        </div>
      </div>
    </ProfileContext>
  );
}
