import type { MouseEvent, ReactNode } from "react";
import { Icon } from "@/components/Icon";
import { documentUrl, pageLabel } from "@/lib/labels";

export type Opened = { id: string; filename: string; page: number | null };

/** Document source affiché à côté de ce qui le cite. */
export function Viewer({ opened, onClose }: { opened: Opened; onClose: () => void }) {
  const url = documentUrl(opened.id, opened.page);
  return (
    <section className="viewer" aria-label={`Document ${opened.filename}`}>
      <header>
        <strong title={opened.filename}>{opened.filename}</strong>
        <span className="muted">{pageLabel(opened.filename, opened.page)}</span>
        <a href={url} target="_blank" rel="noreferrer" aria-label="Ouvrir dans un onglet" title="Ouvrir dans un onglet"><Icon name="external" /></a>
        <button onClick={onClose} aria-label="Fermer le document" title="Fermer"><Icon name="close" /></button>
      </header>
      <iframe key={url} src={url} title={opened.filename} />
    </section>
  );
}

/** Ouvre le document à côté ; sur petit écran ou avec Ctrl, dans un onglet. */
export function SourceLink({ source, onOpen, children, className }: {
  source: Opened; onOpen: (source: Opened) => void; children: ReactNode; className?: string;
}) {
  function open(event: MouseEvent) {
    if (event.ctrlKey || event.metaKey || !window.matchMedia("(min-width: 1101px)").matches) return;
    event.preventDefault();
    onOpen(source);
  }
  return (
    <a className={className} href={documentUrl(source.id, source.page)} target="_blank" rel="noreferrer"
      title={[source.filename, pageLabel(source.filename, source.page)].filter(Boolean).join(", ")} onClick={open}>
      {children}
    </a>
  );
}
