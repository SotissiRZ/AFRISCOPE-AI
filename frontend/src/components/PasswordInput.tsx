"use client";

import { useState, type ComponentProps } from "react";
import { Icon } from "@/components/Icon";

export function PasswordInput(props: Omit<ComponentProps<"input">, "type">) {
  const [visible, setVisible] = useState(false);
  const label = visible ? "Masquer le mot de passe" : "Afficher le mot de passe";
  return (
    <div className="password">
      <input {...props} type={visible ? "text" : "password"} autoCapitalize="none" spellCheck={false} />
      <button type="button" aria-label={label} title={label} onClick={() => setVisible(!visible)}>
        <Icon name={visible ? "hide" : "show"} />
      </button>
    </div>
  );
}
