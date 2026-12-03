"use client";

import { useRouter, useSearchParams } from "next/navigation";
import { Suspense, useEffect, useRef, useState } from "react";
import { AfricaMap } from "@/components/AfricaMap";
import { Answer } from "@/components/Answer";
import { Composer } from "@/components/Composer";
import { Icon } from "@/components/Icon";
import { can, canAnalyze, useProfile } from "@/components/Shell";
import { useApi, type Conversation, type ConversationItem, type Profile } from "@/lib/api";
import { formatDate, typeset } from "@/lib/labels";

const EXAMPLES: { text: string; visible: (profile: Profile) => boolean }[] = [
  { text: "Quels postes dépassent le budget ?", visible: canAnalyze },
  { text: "Quels contrats arrivent à échéance cette année ?", visible: () => true },
  { text: "Qui doit approuver un achat de 3 millions de FCFA ?", visible: () => true },
  { text: "Rédige une note sur la trésorerie", visible: (profile) => can(profile, "reports:create") },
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
  const { data: conversation, error, mutate } = useApi<Conversation>(
    id ? `/conversations/${id}` : null,
    (data) => (data?.pending ? 3000 : 0),
  );
  const [question, setQuestion] = useState("");
  const end = useRef<HTMLDivElement>(null);
  const count = conversation?.messages.length ?? 0;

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

  return (
    <main className="assistant">
      <section className="thread">
        <div className="messages" aria-live="polite">
          {id ? null : (
            <div className="welcome">
              <AfricaMap country={profile.country} />
              <h1>Que voulez-vous savoir ?</h1>
              <p className="lead">Les réponses viennent des documents auxquels vous avez accès, avec leurs sources.</p>
              <ul>
                {EXAMPLES.filter((example) => example.visible(profile)).map(({ text }) => (
                  <li key={text}><button onClick={() => choose(text)}>{text}</button></li>
                ))}
              </ul>
            </div>
          )}
          {error ? <p className="notice bad" role="alert">{error.message}</p> : null}
          {conversation?.messages.map((message) =>
            message.role === "user"
              ? <p key={message.id} className="question">{typeset(message.content)}</p>
              : <Answer key={message.id} message={message} />,
          )}
          {conversation?.pending ? <Waiting since={conversation.messages.at(-1)?.created_at} /> : null}
          <div ref={end} />
        </div>
        <div className="dock">
          <Composer
            value={question}
            onChange={setQuestion}
            onSent={sent}
            conversationId={id}
            disabled={conversation?.pending}
          />
          <p className="muted small">Chaque question est traitée seule : rappelez le contexte si nécessaire.</p>
        </div>
      </section>
      <section className="conversations" aria-label="Conversations">
        <button onClick={() => router.replace("/assistant")}><Icon name="plus" /> Nouvelle question</button>
        {conversations?.map((item) => (
          <button
            key={item.id}
            className="item"
            aria-current={item.id === id ? "true" : undefined}
            onClick={() => router.replace(`/assistant?c=${item.id}`)}
          >
            <span className="name">{item.title}</span>
            <span className="muted small">{formatDate(item.created_at)}</span>
          </button>
        ))}
      </section>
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
        <span className="muted small block">La réponse prend en général une à deux minutes. Vous pouvez quitter cette page.</span>
      </p>
    </div>
  );
}
