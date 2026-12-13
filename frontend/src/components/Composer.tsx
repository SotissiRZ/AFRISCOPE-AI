"use client";

import { useState, type FormEvent, type KeyboardEvent } from "react";
import { Icon } from "@/components/Icon";
import { api, errorMessage, type ConversationItem } from "@/lib/api";

type Props = {
  value: string;
  onChange: (value: string) => void;
  onSent: (conversation: ConversationItem) => unknown;
  conversationId?: string | null;
  disabled?: boolean;
  placeholder?: string;
};

export function Composer({ value, onChange, onSent, conversationId = null, disabled = false, placeholder = "Posez votre question" }: Props) {
  const [failure, setFailure] = useState("");
  const [sending, setSending] = useState(false);
  const blocked = disabled || sending || !value.trim();

  async function send(event?: FormEvent) {
    event?.preventDefault();
    if (blocked) return;
    setSending(true);
    setFailure("");
    try {
      const created = await api<ConversationItem>("/conversations", {
        json: { question: value, conversation_id: conversationId },
      });
      onChange("");
      await onSent(created);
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
    <form className="composer" onSubmit={send}>
      {failure ? <p className="notice bad" role="alert">{failure}</p> : null}
      <div className="field">
        <textarea
          id="question"
          aria-label="Votre question"
          placeholder={placeholder}
          rows={1}
          maxLength={2000}
          value={value}
          onChange={(event) => onChange(event.target.value)}
          onKeyDown={onKeyDown}
        />
        <button className="primary send" aria-label="Envoyer" disabled={blocked}><Icon name="send" /></button>
      </div>
    </form>
  );
}
