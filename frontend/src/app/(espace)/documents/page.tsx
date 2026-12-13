"use client";

import { useState, type DragEvent, type FormEvent } from "react";
import { Icon } from "@/components/Icon";
import { can, useProfile } from "@/components/Shell";
import { SourceLink, Viewer, type Opened } from "@/components/Viewer";
import { api, errorMessage, useApi, type Department, type DocumentItem } from "@/lib/api";
import { CLASSIFICATIONS, DOCUMENT_STATUS, fold, formatDate, formatSize } from "@/lib/labels";

const inProgress = (doc: DocumentItem) => doc.status === "received" || doc.status === "processing";

const extension = (filename: string) => filename.split(".").pop()?.toLowerCase() ?? "";

export default function DocumentsPage() {
  const profile = useProfile();
  const { data: documents, error, mutate } = useApi<DocumentItem[]>("/documents", (data) =>
    data?.some(inProgress) ? 3000 : 0,
  );
  const { data: departments } = useApi<Department[]>("/departments");
  const [failure, setFailure] = useState("");
  const [sending, setSending] = useState(false);
  const [importing, setImporting] = useState(false);
  const [search, setSearch] = useState("");
  const [opened, setOpened] = useState<Opened | null>(null);
  const [dropping, setDropping] = useState(false);
  const [dropped, setDropped] = useState<FileList | null>(null);
  const uploads = can(profile, "documents:upload");
  const choosesDepartment = can(profile, "organization:manage");
  const departmentName = new Map(departments?.map((d) => [d.id, d.name]));
  const shown = documents?.filter((doc) => fold(doc.filename).includes(fold(search)));

  async function run(action: () => Promise<unknown>) {
    setFailure("");
    try {
      await action();
      await mutate();
    } catch (reason) {
      setFailure(errorMessage(reason));
    }
  }

  async function upload(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const data = new FormData(event.currentTarget);
    if (!data.get("department_id")) data.delete("department_id");
    setSending(true);
    await run(async () => {
      await api("/documents", { form: data });
      setImporting(false);
    });
    setSending(false);
  }

  function drag(event: DragEvent, over: boolean) {
    if (!uploads || !event.dataTransfer.types.includes("Files")) return;
    event.preventDefault();
    setDropping(over);
  }

  // Le niveau d'accès reste à choisir : déposer remplit le formulaire, sans envoyer.
  function drop(event: DragEvent) {
    drag(event, false);
    if (!uploads || !event.dataTransfer.files.length) return;
    const one = new DataTransfer();
    one.items.add(event.dataTransfer.files[0]);
    setDropped(one.files);
    setImporting(true);
  }

  function remove(doc: DocumentItem) {
    if (window.confirm(`Supprimer définitivement « ${doc.filename} » ?`)) {
      setOpened(null);
      void run(() => api(`/documents/${doc.id}`, { method: "DELETE" }));
    }
  }

  return (
    <main className={[opened ? "reading" : "", dropping ? "dropping" : ""].join(" ")}
      onDragOver={(event) => drag(event, true)} onDragLeave={(event) => drag(event, false)} onDrop={drop}>
      <div>
        <div className="head">
          <h1>Documents</h1>
          <input type="search" aria-label="Filtrer les documents" placeholder="Filtrer" value={search} onChange={(e) => setSearch(e.target.value)} />
          {uploads ? (
            <button className={importing ? "" : "primary"} aria-expanded={importing} onClick={() => { setDropped(null); setImporting(!importing); }}>
              {importing ? "Annuler" : <><Icon name="plus" /> Importer un fichier</>}
            </button>
          ) : null}
        </div>
        {importing ? (
          <form className="panel row" onSubmit={upload}>
            <div>
              <label htmlFor="file">PDF, Word, Excel, CSV ou texte</label>
              <input id="file" name="file" type="file" ref={(input) => { if (input && dropped && input.files !== dropped) input.files = dropped; }} onChange={() => setDropped(null)} accept=".pdf,.docx,.xlsx,.csv,.txt,.md" required />
            </div>
            <div>
              <label htmlFor="classification">Accès</label>
              <select id="classification" name="classification" defaultValue="internal">
                {["public", "internal", "confidential"].map((key) => (
                  <option key={key} value={key}>{CLASSIFICATIONS[key]}</option>
                ))}
              </select>
            </div>
            {choosesDepartment ? (
              <div>
                <label htmlFor="department_id">Département</label>
                <select id="department_id" name="department_id">
                  <option value="">Toute l&apos;entreprise</option>
                  {departments?.map((d) => <option key={d.id} value={d.id}>{d.name}</option>)}
                </select>
              </div>
            ) : null}
            <button className="primary" disabled={sending}>{sending ? "Envoi…" : "Importer"}</button>
          </form>
        ) : null}
        {uploads && !importing ? (
          <button className="drop" onClick={() => setImporting(true)}>
            <Icon name="upload" /> Glissez un fichier ici ou cliquez : PDF (même numérisé), Word, Excel, CSV ou texte
          </button>
        ) : null}
        {failure || error ? <p className="notice bad" role="alert">{failure || error?.message}</p> : null}
        {documents?.length === 0 ? <p className="muted">Aucun document accessible pour le moment.</p> : null}
        {documents?.length && !shown?.length ? <p className="muted">Aucun document ne correspond à « {search} ».</p> : null}
        {shown?.length ? (
          <section className="panel scroll">
            <table>
              <thead>
                <tr>
                  <th>Document</th><th>État</th><th>Accès</th><th>Département</th><th className="num">Taille</th><th>Importé le</th>
                  <th><span className="hidden">Actions</span></th>
                </tr>
              </thead>
              <tbody>
                {shown.map((doc) => (
                  <tr key={doc.id} aria-current={opened?.id === doc.id ? "true" : undefined}>
                    <th scope="row">
                      <span className={`type ${extension(doc.filename)}`}>{extension(doc.filename)}</span>
                      <SourceLink source={{ id: doc.id, filename: doc.filename, page: null }} onOpen={setOpened}>{doc.filename}</SourceLink>
                    </th>
                    <td>
                      <i className={`dot ${doc.status === "error" ? "bad" : inProgress(doc) ? "warn" : "ok"}`} aria-hidden="true" />
                      {DOCUMENT_STATUS[doc.status]}
                      {doc.error ? <span className="muted block">{doc.error}</span> : null}
                    </td>
                    <td>{CLASSIFICATIONS[doc.classification]}</td>
                    <td>{doc.department_id ? departmentName.get(doc.department_id) : "Toute l'entreprise"}</td>
                    <td className="num">{formatSize(doc.size_bytes)}</td>
                    <td>{formatDate(doc.created_at)}</td>
                    <td className="actions">
                      {uploads && doc.status === "error" ? (
                        <button onClick={() => run(() => api(`/documents/${doc.id}/reindex`, { method: "POST" }))}>Relancer</button>
                      ) : null}
                      {can(profile, "documents:delete") ? <button onClick={() => remove(doc)}>Supprimer</button> : null}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </section>
        ) : null}
      </div>
      {opened ? <Viewer opened={opened} onClose={() => setOpened(null)} /> : null}
    </main>
  );
}
