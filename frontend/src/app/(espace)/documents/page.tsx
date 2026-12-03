"use client";

import { useRef, useState, type FormEvent } from "react";
import { can, useProfile } from "@/components/Shell";
import { api, errorMessage, useApi, type Department, type DocumentItem } from "@/lib/api";
import { CLASSIFICATIONS, DOCUMENT_STATUS, documentUrl, formatDate } from "@/lib/labels";

const inProgress = (doc: DocumentItem) => doc.status === "received" || doc.status === "processing";

export default function DocumentsPage() {
  const profile = useProfile();
  const { data: documents, error, mutate } = useApi<DocumentItem[]>("/documents", (data) =>
    data?.some(inProgress) ? 3000 : 0,
  );
  const { data: departments } = useApi<Department[]>("/departments");
  const [failure, setFailure] = useState("");
  const [sending, setSending] = useState(false);
  const form = useRef<HTMLFormElement>(null);
  const uploads = can(profile, "documents:upload");
  const choosesDepartment = can(profile, "organization:manage");
  const departmentName = new Map(departments?.map((d) => [d.id, d.name]));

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
      form.current?.reset();
    });
    setSending(false);
  }

  function remove(doc: DocumentItem) {
    if (window.confirm(`Supprimer définitivement « ${doc.filename} » ?`)) {
      void run(() => api(`/documents/${doc.id}`, { method: "DELETE" }));
    }
  }

  return (
    <main>
      <h1>Documents</h1>
      {uploads ? (
        <form ref={form} className="panel row" onSubmit={upload}>
          <div>
            <label htmlFor="file">Fichier PDF</label>
            <input id="file" name="file" type="file" accept="application/pdf,.pdf" required />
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
      {failure || error ? <p className="notice bad" role="alert">{failure || error?.message}</p> : null}
      {documents?.length === 0 ? <p className="muted">Aucun document accessible pour le moment.</p> : null}
      {documents?.length ? (
        <section className="panel scroll">
          <table>
            <thead>
              <tr>
                <th>Document</th><th>Accès</th><th>Département</th><th>Importé le</th><th>État</th>
                <th><span className="hidden">Actions</span></th>
              </tr>
            </thead>
            <tbody>
              {documents.map((doc) => (
                <tr key={doc.id}>
                  <th scope="row"><a href={documentUrl(doc.id)} target="_blank" rel="noreferrer">{doc.filename}</a></th>
                  <td>{CLASSIFICATIONS[doc.classification]}</td>
                  <td>{doc.department_id ? departmentName.get(doc.department_id) : "Toute l'entreprise"}</td>
                  <td>{formatDate(doc.created_at)}</td>
                  <td>
                    <span className={`chip ${doc.status === "error" ? "bad" : inProgress(doc) ? "warn" : ""}`}>
                      {DOCUMENT_STATUS[doc.status]}
                    </span>
                    {doc.error ? <span className="small muted block">{doc.error}</span> : null}
                  </td>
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
    </main>
  );
}
