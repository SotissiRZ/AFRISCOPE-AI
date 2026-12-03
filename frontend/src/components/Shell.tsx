"use client";

import Link from "next/link";
import { usePathname, useRouter } from "next/navigation";
import { createContext, useContext, useEffect, type ReactNode } from "react";
import { Icon, type IconName } from "@/components/Icon";
import { Logo } from "@/components/Logo";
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

const PAGES: { href: string; label: string; icon: IconName; visible: (profile: Profile) => boolean }[] = [
  { href: "/", label: "Vue d'ensemble", icon: "overview", visible: canAnalyze },
  { href: "/assistant", label: "Assistant", icon: "assistant", visible: (p) => can(p, "chat:use") },
  { href: "/documents", label: "Documents", icon: "documents", visible: (p) => can(p, "documents:read") },
  { href: "/rapports", label: "Rapports", icon: "reports", visible: (p) => can(p, "reports:create", "reports:validate") },
  { href: "/comptes", label: "Comptes", icon: "accounts", visible: (p) => can(p, "users:manage") },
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
          <p className="brand"><Logo /> AfriScope</p>
          <nav aria-label="Navigation principale">
            {PAGES.filter((page) => page.visible(profile)).map((page) => (
              <Link key={page.href} href={page.href} aria-current={page.href === current ? "page" : undefined}>
                <Icon name={page.icon} />
                <span>{page.label}</span>
                {page.href === "/rapports" && pending?.length ? (
                  <b className="count" aria-label={`${pending.length} à valider`}>{pending.length}</b>
                ) : null}
              </Link>
            ))}
          </nav>
          <div className="account">
            <strong>{profile.organization}</strong>
            <span className="muted small" title={profile.email}>{profile.email}</span>
            <span className="muted small">{ROLES[profile.role] ?? profile.role}</span>
            <button onClick={logout}><Icon name="logout" /> <span>Déconnexion</span></button>
          </div>
        </aside>
        {children}
      </div>
    </ProfileContext>
  );
}
