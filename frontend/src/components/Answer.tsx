import { Icon } from "@/components/Icon";
import { documentUrl, typeset } from "@/lib/labels";
import type { Citation, Message, Statement } from "@/lib/api";

const STATUS: Record<string, { label: string; tone: string }> = {
  abstained: { label: "Pas de réponse dans vos documents", tone: "warn" },
  failed: { label: "Réponse impossible", tone: "bad" },
  awaiting_validation: { label: "En attente de validation", tone: "warn" },
};

const sourceUrl = (citation: Citation) => documentUrl(citation.document_id, citation.page_start);

export function Answer({ message }: { message: Message }) {
  const { details, citations } = message;
  const status = details.status ? STATUS[details.status] : undefined;
  return (
    <article className="answer">
      {status ? <span className={`chip ${status.tone}`}>{status.label}</span> : null}
      <p className="text">{typeset(message.content)}</p>
      <Statements title="Éléments factuels" items={details.facts} citations={citations} />
      <Statements title="Déductions" items={details.deductions} citations={citations} />
      <Notes title="Contradictions entre sources" items={details.contradictions} />
      <Notes title="Informations manquantes" items={details.missing_information} />
      <Notes title="À vérifier" items={details.warnings} />
      {citations.length > 0 ? (
        <>
          <h3>Sources</h3>
          <ul className="sources">
            {citations.map((citation) => (
              <li key={citation.number}>
                <a href={sourceUrl(citation)} target="_blank" rel="noreferrer">
                  <Icon name="documents" />
                  <span>
                    S{citation.number}. {citation.filename}
                    <span className="muted small block">
                      {citation.page_start ? `Page ${citation.page_start}` : "Ouvrir le document"}
                    </span>
                  </span>
                </a>
              </li>
            ))}
          </ul>
        </>
      ) : null}
    </article>
  );
}

function Statements({ title, items, citations }: { title: string; items?: Statement[]; citations: Citation[] }) {
  if (!items?.length) return null;
  return (
    <>
      <h3>{title}</h3>
      <ul>
        {items.map((item, index) => (
          <li key={index}>
            {typeset(item.text)}{" "}
            {citations.filter((citation) => item.sources.includes(citation.number)).map((citation) => (
              <a key={citation.number} className="ref" href={sourceUrl(citation)} target="_blank" rel="noreferrer">
                S{citation.number}
              </a>
            ))}{" "}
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
      <ul>{items.map((item, index) => <li key={index}>{typeset(item)}</li>)}</ul>
    </>
  );
}
