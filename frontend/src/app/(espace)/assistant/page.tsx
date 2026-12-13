"use client";

import { useRouter, useSearchParams } from "next/navigation";
import { Fragment, Suspense, useEffect, useRef, useState } from "react";
import { Answer } from "@/components/Answer";
import { Composer } from "@/components/Composer";
import { Icon } from "@/components/Icon";
import { can, useProfile } from "@/components/Shell";
import { Suggestions } from "@/components/Suggestions";
import { SourceLink, Viewer, type Opened } from "@/components/Viewer";
import { useApi, type Conversation, type ConversationItem, type DocumentItem } from "@/lib/api";
import { formatDate, typeset } from "@/lib/labels";

/** Un calcul répond aussitôt, une lecture de documents prend des minutes : relire souvent au début seulement. */
const refresh = (data?: Conversation) => {
  if (!data?.pending) return 0;
  return Date.now() - Date.parse(data.messages.at(-1)?.created_at ?? "") < 10_000 ? 700 : 3000;
};

function period(value: string): string {
  const now = new Date();
  const days = (Number(new Date(now.getFullYear(), now.getMonth(), now.getDate())) - Date.parse(value)) / 86_400_000;
  return days <= 0 ? "Aujourd'hui" : days <= 7 ? "Sept derniers jours" : "Plus ancien";
}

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
    refresh,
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

  function show(conversationId: string | null) {
    setOpened(null);
    router.replace(conversationId ? `/assistant?c=${conversationId}` : "/assistant");
  }

  return (
    <main className={opened ? "assistant reading" : "assistant"}>
      <section className="conversations" aria-label="Conversations">
        <button onClick={() => show(null)}><Icon name="plus" /> Nouvelle question</button>
        {conversations?.map((item, index) => {
          const title = period(item.created_at);
          const first = index === 0 || title !== period(conversations[index - 1].created_at);
          return (
            <Fragment key={item.id}>
              {first ? <h2>{title}</h2> : null}
              <button className="item" title={formatDate(item.created_at)} aria-current={item.id === id ? "true" : undefined} onClick={() => show(item.id)}>
                <span className="name">{item.title}</span>
              </button>
            </Fragment>
          );
        })}
      </section>
      <section className="thread">
        <div className="messages" aria-live="polite">
          {id ? null : (
            <div className="welcome">
              <h1>Interrogez vos documents</h1>
              <p className="muted">
                Chaque réponse cite la page d&apos;où elle vient. Si vos documents ne disent rien, l&apos;assistant le dit.
              </p>
              <Suggestions onSent={sent} />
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
          <Composer value={question} onChange={setQuestion} onSent={sent} conversationId={id} disabled={conversation?.pending}
            placeholder={id ? "Posez une question de suite, par exemple « Et le mois précédent ? »" : undefined} />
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
        <strong>Recherche dans vos documents</strong> <span aria-hidden="true">{seconds} s</span>
        {seconds > 4 ? (
          <span className="muted block">
            Une réponse rédigée prend une à trois minutes sur cet ordinateur. Vous pouvez quitter cette page : elle vous attendra ici.
          </span>
        ) : null}
      </p>
    </div>
  );
}
