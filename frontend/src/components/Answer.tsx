import { documentUrl } from "@/lib/labels";
import type { Message, Statement } from "@/lib/api";

const STATUS: Record<string, { label: string; tone: string }> = {
  abstained: { label: "Pas de réponse dans vos documents", tone: "warn" },
  failed: { label: "Réponse impossible", tone: "bad" },
  awaiting_validation: { label: "En attente de validation", tone: "warn" },
};

export function Answer({ message }: { message: Message }) {
  const { details, citations } = message;
  const status = details.status ? STATUS[details.status] : undefined;
  return (
    <article className="answer">
      {status ? <span className={`chip ${status.tone}`}>{status.label}</span> : null}
      <p className="text">{message.content}</p>
      <Statements title="Éléments factuels" items={details.facts} />
      <Statements title="Déductions" items={details.deductions} />
      <Notes title="Contradictions entre sources" items={details.contradictions} />
      <Notes title="Informations manquantes" items={details.missing_information} />
      <Notes title="À vérifier" items={details.warnings} />
      {citations.length > 0 ? (
        <>
          <h3>Sources</h3>
          <ul className="sources">
            {citations.map((citation) => (
              <li key={citation.number}>
                <a href={documentUrl(citation.document_id, citation.page_start)} target="_blank" rel="noreferrer">
                  S{citation.number}. {citation.filename}{citation.page_start ? `, page ${citation.page_start}` : ""}
                </a>
                {citation.section_title ? <span className="muted"> {citation.section_title}</span> : null}
              </li>
            ))}
          </ul>
        </>
      ) : null}
    </article>
  );
}

function Statements({ title, items }: { title: string; items?: Statement[] }) {
  if (!items?.length) return null;
  return (
    <>
      <h3>{title}</h3>
      <ul>
        {items.map((item, index) => (
          <li key={index}>
            {item.text} <span className="muted">{item.sources.map((n) => `S${n}`).join(", ")}</span>{" "}
            {item.verified ? null : <span className="chip warn" title={item.issues.join(" ; ")}>Non vérifié</span>}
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
      <ul>{items.map((item, index) => <li key={index}>{item}</li>)}</ul>
    </>
  );
}
