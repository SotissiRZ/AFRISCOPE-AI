"use client";

import { useRouter } from "next/navigation";
import { useEffect, useRef, useState, type FormEvent, type KeyboardEvent } from "react";
import { Icon, type IconName } from "@/components/Icon";
import { api, errorMessage, useApi, type ConversationItem, type DocumentItem } from "@/lib/api";
import { documentUrl, fold } from "@/lib/labels";

type Entry = { key: string; icon: IconName; label: string; hint: string; run: () => unknown };

/** Une seule barre pour interroger les documents, les retrouver et changer de page (Ctrl+K). */
export function CommandBar({ pages }: { pages: { href: string; label: string; icon: IconName }[] }) {
  const router = useRouter();
  const dialog = useRef<HTMLDialogElement>(null);
  const [opened, setOpened] = useState(false);
  const [text, setText] = useState("");
  const [active, setActive] = useState(0);
  const [failure, setFailure] = useState("");
  const { data: documents } = useApi<DocumentItem[]>(opened ? "/documents" : null);
  const { data: conversations } = useApi<ConversationItem[]>(opened ? "/conversations" : null);

  function open() {
    setText("");
    setActive(0);
    setFailure("");
    setOpened(true);
    dialog.current?.showModal();
  }

  useEffect(() => {
    const onKey = (event: globalThis.KeyboardEvent) => {
      if ((event.ctrlKey || event.metaKey) && event.key.toLowerCase() === "k") {
        event.preventDefault();
        open();
      }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, []);

  async function ask() {
    const { id } = await api<ConversationItem>("/conversations", { json: { question: text } });
    router.push(`/assistant?c=${id}`);
  }

  const wanted = fold(text);
  const matches = (label: string) => fold(label).includes(wanted);
  const entries: Entry[] = [
    ...(text.trim().length > 2 ? [{ key: "ask", icon: "assistant" as const, label: text, hint: "Demander à l'assistant", run: ask }] : []),
    ...pages.filter((page) => matches(page.label)).map((page) => (
      { key: page.href, icon: page.icon, label: page.label, hint: "Page", run: () => router.push(page.href) })),
    ...(documents ?? []).filter((doc) => matches(doc.filename)).slice(0, 5).map((doc) => (
      { key: doc.id, icon: "documents" as const, label: doc.filename, hint: "Document", run: () => window.open(documentUrl(doc.id)) })),
    ...(conversations ?? []).filter((item) => matches(item.title ?? "")).slice(0, 4).map((item) => (
      { key: item.id, icon: "assistant" as const, label: item.title ?? "", hint: "Conversation", run: () => router.push(`/assistant?c=${item.id}`) })),
  ];

  async function run(entry: Entry | undefined) {
    if (!entry) return;
    try {
      await entry.run();
      dialog.current?.close();
    } catch (reason) {
      setFailure(errorMessage(reason));
    }
  }

  function onKeyDown(event: KeyboardEvent) {
    const move = { ArrowDown: 1, ArrowUp: -1 }[event.key];
    if (!move || !entries.length) return;
    event.preventDefault();
    setActive((active + move + entries.length) % entries.length);
  }

  return (
    <>
      <button className="command" onClick={open}>
        <Icon name="search" /> <span>Rechercher ou poser une question</span> <kbd>Ctrl K</kbd>
      </button>
      <dialog ref={dialog} className="palette" aria-label="Recherche" onClose={() => setOpened(false)}
        onClick={(event) => event.target === dialog.current && dialog.current?.close()}>
        <form onSubmit={(event: FormEvent) => { event.preventDefault(); void run(entries[active]); }}>
          <input
            aria-label="Rechercher ou poser une question"
            placeholder="Un document, une page, une question…"
            value={text}
            maxLength={2000}
            autoFocus
            onChange={(event) => { setText(event.target.value); setActive(0); }}
            onKeyDown={onKeyDown}
          />
          {failure ? <p className="notice bad" role="alert">{failure}</p> : null}
          <ul>
            {entries.map((entry, index) => (
              <li key={entry.key}>
                <button type="button" aria-current={index === active} onMouseMove={() => setActive(index)} onClick={() => run(entry)}>
                  <Icon name={entry.icon} /> <span>{entry.label}</span> <small>{entry.hint}</small>
                </button>
              </li>
            ))}
          </ul>
        </form>
      </dialog>
    </>
  );
}
