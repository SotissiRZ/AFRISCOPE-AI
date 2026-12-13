"use client";

import { useState } from "react";
import { Icon, type IconName } from "@/components/Icon";
import { can, canAnalyze, useProfile } from "@/components/Shell";
import { api, errorMessage, type ConversationItem, type Profile } from "@/lib/api";
import { typeset } from "@/lib/labels";

type Suggestion = { text: string; hint: string; icon: IconName; visible: (profile: Profile) => boolean };

const SUGGESTIONS: Suggestion[] = [
  { text: "Comment évoluent les ventes ?", hint: "Calcul sur toutes vos ventes", icon: "trend", visible: canAnalyze },
  { text: "Quels postes dépassent le budget ?", hint: "Écarts calculés, sans estimation", icon: "overview", visible: canAnalyze },
  { text: "Qui approuve les achats de plus de 25 millions de FCFA ?", hint: "Règle et page de la procédure", icon: "documents", visible: () => true },
  { text: "Rédige un rapport sur les ventes", hint: "Brouillon soumis à validation", icon: "reports", visible: (p) => canAnalyze(p) && can(p, "reports:create") },
  { text: "Quels contrats arrivent à échéance cette année ?", hint: "Dates et préavis avec leur source", icon: "documents", visible: (p) => !canAnalyze(p) },
];

/** Questions prêtes à l'emploi, envoyées en un clic. */
export function Suggestions({ onSent }: { onSent: (conversation: ConversationItem) => unknown }) {
  const profile = useProfile();
  const [busy, setBusy] = useState(false);
  const [failure, setFailure] = useState("");

  async function ask(question: string) {
    setBusy(true);
    setFailure("");
    try {
      await onSent(await api<ConversationItem>("/conversations", { json: { question, conversation_id: null } }));
    } catch (reason) {
      setFailure(errorMessage(reason));
    } finally {
      setBusy(false);
    }
  }

  return (
    <>
      <ul className="suggestions" aria-label="Questions suggérées">
        {SUGGESTIONS.filter((item) => item.visible(profile)).map(({ text, hint, icon }) => (
          <li key={text}>
            <button disabled={busy} onClick={() => ask(text)}>
              <Icon name={icon} />
              <span><strong>{typeset(text)}</strong> <span className="muted">{hint}</span></span>
            </button>
          </li>
        ))}
      </ul>
      {failure ? <p className="notice bad" role="alert">{failure}</p> : null}
    </>
  );
}
