"use client";

import { useRouter, useSearchParams } from "next/navigation";
import { Suspense, useEffect, useRef, useState } from "react";
import { Answer } from "@/components/Answer";
import { Composer } from "@/components/Composer";
import { Icon } from "@/components/Icon";
import { can, canAnalyze, useProfile } from "@/components/Shell";
import { SourceLink, Viewer, type Opened } from "@/components/Viewer";
import { useApi, type Conversation, type ConversationItem, type DocumentItem, type Profile } from "@/lib/api";
import { formatDate, typeset } from "@/lib/labels";

const EXAMPLES: { text: string; hint: string; visible: (profile: Profile) => boolean }[] = [
  { text: "Quels postes dépassent le budget ?", hint: "Écarts calculés, sans estimation", visible: canAnalyze },
  { text: "Quels contrats arrivent à échéance cette année ?", hint: "Dates et préavis avec leur source", visible: () => true },
  { text: "Qui doit approuver un achat de 3 millions de FCFA ?", hint: "Règle et page de la procédure", visible: () => true },
  { text: "Rédige une note sur la trésorerie", hint: "Brouillon soumis à validation", visible: (p) => can(p, "reports:create") },
];

export default function AssistantPage() {
  return (
    <Suspense>
      <Assistant />
    </Suspense>
  );
}

function Assistant() {
  const router = useRouter();
  const profile = useProfile();
  const id = useSearchParams().get("c");
  const { data: conversations, mutate: reloadList } = useApi<ConversationItem[]>("/conversations");
  const { data: documents } = useApi<DocumentItem[]>(can(profile, "documents:read") ? "/documents" : null);
  const { data: conversation, error, mutate } = useApi<Conversation>(
    id ? `/conversations/${id}` : null,
    (data) => (data?.pending ? 3000 : 0),
  );
  const [question, setQuestion] = useState("");
  const [opened, setOpened] = useState<Opened | null>(null);
  const end = useRef<HTMLDivElement>(null);
  const count = conversation?.messages.length ?? 0;
  const indexed = documents?.filter((doc) => doc.status === "indexed") ?? [];

  useEffect(() => {
    if (count > 0) end.current?.scrollIntoView({ block: "end" });
  }, [count]);

  async function sent(created: ConversationItem) {
    if (created.id === id) await mutate();
    else router.replace(`/assistant?c=${created.id}`);
    void reloadList();
  }

  function choose(text: string) {
    setQuestion(text);
    document.getElementById("question")?.focus();
  }

  function show(conversationId: string | null) {
    setOpened(null);
    router.replace(conversationId ? `/assistant?c=${conversationId}` : "/assistant");
  }

  return (
    <main className={opened ? "assistant reading" : "assistant"}>
      <section className="conversations" aria-label="Conversations">
        <button onClick={() => show(null)}><Icon name="plus" /> Nouvelle question</button>
        {conversations?.map((item) => (
          <button key={item.id} className="item" aria-current={item.id === id ? "true" : undefined} onClick={() => show(item.id)}>
            <span className="name">{item.title}</span>
            <span className="muted">{formatDate(item.created_at)}</span>
          </button>
        ))}
      </section>
      <section className="thread">
        <div className="messages" aria-live="polite">
          {id ? null : (
            <div className="welcome">
              <h1>Interrogez vos documents</h1>
              <p className="muted">
                Chaque réponse cite la page d&apos;où elle vient. Si vos documents ne disent rien, l&apos;assistant le dit.
              </p>
              <ul>
                {EXAMPLES.filter((example) => example.visible(profile)).map(({ text, hint }) => (
                  <li key={text}>
                    <button onClick={() => choose(text)}><strong>{typeset(text)}</strong> <span className="muted">{hint}</span></button>
                  </li>
                ))}
              </ul>
              {indexed.length ? (
                <>
                  <h2>Documents consultables avec votre compte</h2>
                  <table>
                    <tbody>
                      {indexed.slice(0, 8).map((doc) => (
                        <tr key={doc.id}>
                          <th scope="row">
                            <SourceLink source={{ id: doc.id, filename: doc.filename, page: null }} onOpen={setOpened}>{doc.filename}</SourceLink>
                          </th>
                          <td className="num muted">{formatDate(doc.created_at)}</td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </>
              ) : null}
            </div>
          )}
          {error ? <p className="notice bad" role="alert">{error.message}</p> : null}
          {conversation?.messages.map((message) =>
            message.role === "user"
              ? <p key={message.id} className="question">{typeset(message.content)}</p>
              : <Answer key={message.id} message={message} onOpen={setOpened} />,
          )}
          {conversation?.pending ? <Waiting since={conversation.messages.at(-1)?.created_at} /> : null}
          <div ref={end} />
        </div>
        <div className="dock">
          <Composer value={question} onChange={setQuestion} onSent={sent} conversationId={id} disabled={conversation?.pending} />
          <p className="muted">Chaque question est traitée seule : rappelez le contexte si nécessaire.</p>
        </div>
      </section>
      {opened ? <Viewer opened={opened} onClose={() => setOpened(null)} /> : null}
    </main>
  );
}

function Waiting({ since }: { since?: string }) {
  const [now, setNow] = useState(() => Date.now());
  useEffect(() => {
    const timer = setInterval(() => setNow(Date.now()), 1000);
    return () => clearInterval(timer);
  }, []);
  const seconds = since ? Math.max(0, Math.round((now - Date.parse(since)) / 1000)) : 0;
  return (
    <div className="waiting" role="status">
      <span className="scope" aria-hidden="true"><i /><i /><i /></span>
      <p>
        <strong>Lecture de vos documents</strong> <span aria-hidden="true">{seconds} s</span>
        <span className="muted block">En général deux à trois minutes. Vous pouvez quitter cette page.</span>
      </p>
    </div>
  );
}
