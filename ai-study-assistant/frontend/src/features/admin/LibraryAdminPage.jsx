import { useCallback, useEffect, useRef, useState } from "react";
import { deleteDocument, getErrorMessage, listAllDocuments, listLibrary, uploadLibraryBook } from "../../services/api";
import { BOOK_SERIES, GRADES, SHARED_SERIES, SUBJECTS } from "../../utils/library";

import { useT } from "../../i18n/useT";
import { msg } from "../../i18n/language";
const STATUS_TEXT = {
  pending: msg("Waiting in queue…"),
  chunking: msg("Processing…"),
  embedded: msg("Ready"),
  failed: msg("Failed"),
};
const ACCEPT = ".pdf,.docx,.pptx,.md";

// Admin page for the shared textbook library: every learner of the chosen grade (and series) searches these books
// alongside their own documents.
export default function LibraryAdminPage() {
  const t = useT();
  const [books, setBooks] = useState(null);
  const [userDocs, setUserDocs] = useState(null);   // every user's personal documents (admin oversight)
  const [form, setForm] = useState({ grade: "1", subject: "toan", series: "ket_noi" });
  const [file, setFile] = useState(null);
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState(null);
  const fileInput = useRef(null);

  const refresh = useCallback(() => {
    listLibrary()
      .then((res) => setBooks(res.data))
      .catch((err) => setMessage({ tone: "err", text: getErrorMessage(err, t("Could not load the library.")) }));
    listAllDocuments()
      .then((res) => setUserDocs(res.data))
      .catch((err) => setMessage({ tone: "err", text: getErrorMessage(err, t("Could not load user documents.")) }));
  }, [t]);

  useEffect(() => {
    refresh();
  }, [refresh]);

  // Poll while a book is still being processed (OCR + embedding of a whole textbook takes minutes).
  const processing = (books || []).some((b) => b.status !== "embedded" && b.status !== "failed");
  useEffect(() => {
    if (!processing) return undefined;
    const timer = setInterval(refresh, 5000);
    return () => clearInterval(timer);
  }, [processing, refresh]);

  const setField = (field) => (e) => setForm((prev) => ({ ...prev, [field]: e.target.value }));

  const handleUpload = async (e) => {
    e.preventDefault();
    if (!file || busy) return;
    setBusy(true);
    setMessage(null);
    try {
      await uploadLibraryBook(file, { grade: Number(form.grade), subject: form.subject, series: form.series });
      setMessage({ tone: "ok", text: t("\"{name}\" was added and is being processed.", { name: file.name }) });
      setFile(null);
      if (fileInput.current) fileInput.current.value = "";
      refresh();
    } catch (err) {
      setMessage({ tone: "err", text: getErrorMessage(err, t("Could not upload the textbook.")) });
    } finally {
      setBusy(false);
    }
  };

  const handleDelete = async (book) => {
    if (!window.confirm(t("Remove \"{name}\" from the library for every learner?", { name: book.filename }))) return;
    try {
      await deleteDocument(book.id);
      refresh();
    } catch (err) {
      setMessage({ tone: "err", text: getErrorMessage(err, t("Could not remove the textbook.")) });
    }
  };

  const handleDeleteUserDoc = async (doc) => {
    if (!window.confirm(t("Delete \"{name}\" uploaded by {owner}? This cannot be undone.", { name: doc.filename, owner: doc.owner_name }))) return;
    try {
      await deleteDocument(doc.id);
      refresh();
    } catch (err) {
      setMessage({ tone: "err", text: getErrorMessage(err, t("Could not delete the document.")) });
    }
  };

  return (
    <div className="page page--wide">
      <header className="page-head">
        <h1 className="page-title">{t("Textbook library")}</h1>
        <p className="page-sub">
          {t("Textbooks added here are searched by every learner of that grade (and textbook series), next to their own documents. Learners cannot see or edit this page.")}
        </p>
      </header>

      <form className="card card-pad" onSubmit={handleUpload}>
        <h2 className="card-title">{t("Add a textbook")}</h2>
        <div className="form-grid" style={{ marginTop: 16 }}>
          <div className="field">
            <label className="label" htmlFor="lib-file">{t("File")}</label>
            <input
              id="lib-file"
              ref={fileInput}
              className="input"
              type="file"
              accept={ACCEPT}
              onChange={(e) => setFile(e.target.files?.[0] || null)}
            />
          </div>
          <div className="field">
            <label className="label" htmlFor="lib-grade">{t("Grade")}</label>
            <select id="lib-grade" className="input" value={form.grade} onChange={setField("grade")}>
              {GRADES.map((g) => <option key={g} value={String(g)}>{t("Grade")} {g}</option>)}
            </select>
          </div>
          <div className="field">
            <label className="label" htmlFor="lib-subject">{t("Subject")}</label>
            <select id="lib-subject" className="input" value={form.subject} onChange={setField("subject")}>
              {SUBJECTS.map(([code, name]) => <option key={code} value={code}>{name}</option>)}
            </select>
          </div>
          <div className="field">
            <label className="label" htmlFor="lib-series">{t("Textbook series")}</label>
            <select id="lib-series" className="input" value={form.series} onChange={setField("series")}>
              {BOOK_SERIES.map(([code, name]) => <option key={code} value={code}>{name}</option>)}
            </select>
            {form.series === SHARED_SERIES && (
              <span className="field-hint">{t("Shown to learners of this grade whatever series their school uses.")}</span>
            )}
          </div>
        </div>
        <p className="field-hint" style={{ marginTop: 12 }}>
          {t("Lessons are detected from headings like “Bài 12. Phép cộng” so answers can cite the lesson and page.")}
        </p>
        {message && (
          <p className={`note note--${message.tone}`} role={message.tone === "err" ? "alert" : "status"} style={{ marginTop: 12 }}>
            {message.text}
          </p>
        )}
        <div className="actions" style={{ marginTop: 16 }}>
          <button type="submit" className="btn btn--primary" disabled={!file || busy}>
            {busy ? t("Uploading…") : t("Add to library")}
          </button>
        </div>
      </form>

      <section className="card card-pad">
        <h2 className="card-title">{t("Books")}</h2>
        {books === null ? (
          <p className="page-sub"><span className="spinner" /> {t("Loading…")}</p>
        ) : books.length === 0 ? (
          <p className="page-sub">{t("No textbooks yet.")}</p>
        ) : (
          <table className="coin-table" style={{ marginTop: 12, width: "100%" }}>
            <thead>
              <tr>
                <th>{t("Book")}</th>
                <th>{t("Grade")}</th>
                <th>{t("Subject")}</th>
                <th>{t("Series")}</th>
                <th>{t("Status")}</th>
                <th />
              </tr>
            </thead>
            <tbody>
              {books.map((b) => (
                <tr key={b.id}>
                  <td>{b.filename}</td>
                  <td>{b.grade_level}</td>
                  <td>{b.subject_name}</td>
                  <td>{b.series_name || "—"}</td>
                  <td>
                    <StatusCell doc={b} />
                  </td>
                  <td>
                    <button type="button" className="btn btn--danger" onClick={() => handleDelete(b)}>
                      {t("Remove")}
                    </button>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </section>

      <section className="card card-pad">
        <h2 className="card-title">{t("Users' personal documents")}</h2>
        <p className="page-sub">
          {t("Personal documents are private to their owner and the owner's family. As an administrator you can review and remove them here.")}
        </p>
        {userDocs === null ? (
          <p className="page-sub"><span className="spinner" /> {t("Loading…")}</p>
        ) : userDocs.length === 0 ? (
          <p className="page-sub">{t("No personal documents yet.")}</p>
        ) : (
          <table className="coin-table" style={{ marginTop: 12, width: "100%" }}>
            <thead>
              <tr>
                <th>{t("Document")}</th>
                <th>{t("Owner")}</th>
                <th>{t("Status")}</th>
                <th />
              </tr>
            </thead>
            <tbody>
              {userDocs.map((d) => (
                <tr key={d.id}>
                  <td>{d.filename}</td>
                  <td>{d.owner_name}</td>
                  <td>
                    <StatusCell doc={d} />
                  </td>
                  <td>
                    <button type="button" className="btn btn--danger" onClick={() => handleDeleteUserDoc(d)}>
                      {t("Delete")}
                    </button>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </section>
    </div>
  );
}

// "Failed" plus the reason the worker stored (damaged PDF, nothing to extract, a timeout...), so the admin knows
// whether to re-download the file or simply upload it again.
function StatusCell({ doc }) {
  const text = STATUS_TEXT[doc.status] || doc.status;
  if (doc.status !== "failed" || !doc.error) return text;
  return (
    <>
      <span className="lib-status-failed">{text}</span>
      <small className="lib-status-reason">{doc.error}</small>
    </>
  );
}
