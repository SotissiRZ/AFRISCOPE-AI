"use client";

import { useRouter, useSearchParams } from "next/navigation";
import { Suspense, useEffect, useRef, useState, type FormEvent, type KeyboardEvent } from "react";
import { Answer } from "@/components/Answer";
import { can, useProfile } from "@/components/Shell";
import { api, errorMessage, useApi, type Conversation, type ConversationItem } from "@/lib/api";
import { formatDate } from "@/lib/labels";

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
  const [failure, setFailure] = useState("");
  const [sending, setSending] = useState(false);
  const end = useRef<HTMLDivElement>(null);
  const count = conversation?.messages.length ?? 0;

  useEffect(() => {
    if (count > 0) end.current?.scrollIntoView({ block: "end" });
  }, [count]);

  async function send(event?: FormEvent) {
    event?.preventDefault();
    if (!question.trim() || sending || conversation?.pending) return;
    setSending(true);
    setFailure("");
    try {
      const created = await api<ConversationItem>("/conversations", { json: { question, conversation_id: id } });
      setQuestion("");
      if (created.id === id) await mutate();
      else router.replace(`/assistant?c=${created.id}`);
      void reloadList();
    } catch (reason) {
      setFailure(errorMessage(reason));
    } finally {
      setSending(false);
    }
  }

  function onKeyDown(event: KeyboardEvent) {
    if (event.key === "Enter" && !event.shiftKey) {
      event.preventDefault();
      void send();
    }
  }

  return (
    <main className="assistant">
      <section className="conversations" aria-label="Conversations">
        <button onClick={() => router.replace("/assistant")}>Nouvelle question</button>
        {conversations?.map((item) => (
          <button
            key={item.id}
            className="item"
            aria-current={item.id === id ? "true" : undefined}
            onClick={() => router.replace(`/assistant?c=${item.id}`)}
          >
            {item.title}
            <span className="muted small">{formatDate(item.created_at)}</span>
          </button>
        ))}
      </section>
      <section className="thread">
        <div className="messages" aria-live="polite">
          {id ? null : (
            <div className="welcome">
              <h1>Que voulez-vous savoir ?</h1>
              <p className="muted">
                L&apos;assistant répond à partir des documents auxquels vous avez accès et cite ses sources.
                {can(profile, "reports:create") ? " Vous pouvez aussi lui demander de rédiger une note ou un rapport." : null}
              </p>
            </div>
          )}
          {error ? <p className="notice bad" role="alert">{error.message}</p> : null}
          {conversation?.messages.map((message) =>
            message.role === "user"
              ? <p key={message.id} className="question">{message.content}</p>
              : <Answer key={message.id} message={message} />,
          )}
          {conversation?.pending ? <Waiting since={conversation.messages.at(-1)?.created_at} /> : null}
          <div ref={end} />
        </div>
        <form className="composer" onSubmit={send}>
          {failure ? <p className="notice bad" role="alert">{failure}</p> : null}
          <textarea
            aria-label="Votre question"
            placeholder="Posez une question sur vos documents"
            rows={2}
            maxLength={2000}
            value={question}
            onChange={(event) => setQuestion(event.target.value)}
            onKeyDown={onKeyDown}
          />
          <button className="primary" disabled={sending || conversation?.pending || !question.trim()}>Envoyer</button>
          <p className="muted small">Chaque question est traitée seule : rappelez le contexte si nécessaire.</p>
        </form>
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
    <p className="waiting" role="status">
      Recherche et rédaction en cours, en général une à deux minutes. <span aria-hidden="true">{seconds} s</span>
    </p>
  );
}
