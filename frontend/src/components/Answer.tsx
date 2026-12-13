import Link from "next/link";
import { Icon } from "@/components/Icon";
import { SourceLink, type Opened } from "@/components/Viewer";
import type { Citation, Message, Statement } from "@/lib/api";
import { pageLabel, typeset } from "@/lib/labels";

const STATUS: Record<string, { label: string; tone: string }> = {
  abstained: { label: "Pas de réponse dans vos documents", tone: "warn" },
  failed: { label: "Réponse impossible", tone: "bad" },
  awaiting_validation: { label: "En attente de validation", tone: "warn" },
};

// Le document n'est pas en cause : le dire évite de chercher au mauvais endroit.
const REASONS: typeof STATUS = {
  permission: { label: "Droits insuffisants", tone: "warn" },
  out_of_scope: { label: "Demande non prise en charge", tone: "warn" },
  unclear: { label: "Précision demandée", tone: "warn" },
};

type OpenSource = (source: Opened) => void;
const toSource = (c: Citation): Opened => ({ id: c.document_id, filename: c.filename, page: c.page_start });

export function Answer({ message, onOpen }: { message: Message; onOpen: OpenSource }) {
  const { details, citations } = message;
  const status = (details.status === "abstained" && REASONS[details.reason ?? ""]) || STATUS[details.status ?? ""];
  const facts = details.facts ?? [];
  // La réponse est souvent la suite des faits : ils s'affichent alors une seule fois, avec leurs sources.
  const statements = [...facts, ...(details.deductions ?? [])].map((item) => item.text).join("\n");
  const listed = facts.length > 0 && message.content === statements;
  const verified = facts.filter((fact) => fact.verified).length;
  return (
    <article className="answer">
      {details.understood ? <p className="understood">Question comprise : {typeset(details.understood)}</p> : null}
      {status ? <span className={`chip ${status.tone}`}>{status.label}</span> : null}
      {listed ? <Statements items={facts} citations={citations} onOpen={onOpen} /> : <p className="text">{typeset(message.content)}</p>}
      {facts.length ? (
        <p className="proof">
          <i className={`dot ${verified === facts.length ? "ok" : "warn"}`} aria-hidden="true" />
          {verified} fait{verified > 1 ? "s" : ""} sur {facts.length} retrouvé{verified > 1 ? "s" : ""} dans{" "}
          {citations.length} source{citations.length > 1 ? "s" : ""}
        </p>
      ) : null}
      {listed ? null : <Statements title="Faits" items={facts} citations={citations} onOpen={onOpen} />}
      <Statements title="Déductions" items={details.deductions} citations={citations} onOpen={onOpen} />
      <Notes title="Contradictions entre sources" items={details.contradictions} />
      <Notes title="Informations manquantes" items={details.missing_information} />
      <Notes title="À vérifier" items={details.warnings} />
      {details.status === "awaiting_validation" ? (
        <Link className="button" href="/rapports"><Icon name="reports" /> Lire et valider le rapport</Link>
      ) : null}
      {citations.length > 0 ? (
        <ul className="sources" aria-label="Sources">
          {citations.map((citation) => (
            <li key={citation.number}>
              <SourceLink source={toSource(citation)} onOpen={onOpen}>
                <Icon name="documents" />
                <span>{citation.filename}</span>
                <span className="muted">{pageLabel(citation.filename, citation.page_start)}</span>
              </SourceLink>
            </li>
          ))}
        </ul>
      ) : null}
    </article>
  );
}

function Statements({ title, items, citations, onOpen }: {
  title?: string; items?: Statement[]; citations: Citation[]; onOpen: OpenSource;
}) {
  if (!items?.length) return null;
  return (
    <>
      {title ? <h3>{title}</h3> : null}
      <ul className={title ? "facts" : "facts main"}>
        {items.map((item, index) => (
          <li key={index}>
            <span>
              {typeset(item.text)}{" "}
              {item.verified ? null : <span className="chip warn" title={item.issues.join(" ; ")}>Non vérifié</span>}
            </span>
            <span>
              {citations.filter((citation) => item.sources.includes(citation.number)).map((citation) => (
                <SourceLink key={citation.number} className="ref" source={toSource(citation)} onOpen={onOpen}>
                  {pageLabel(citation.filename, citation.page_start).replace("page", "p.") || "source"}
                </SourceLink>
              ))}
            </span>
          </li>
        ))}
      </ul>
    </>
  );
}

function Notes({ title, items }: { title: string; items?: string[] }) {
  if (!items?.length) return null;
  return (
    <>
      <h3>{title}</h3>
      <ul>{items.map((item, index) => <li key={index}>{typeset(item)}</li>)}</ul>
    </>
  );
}
