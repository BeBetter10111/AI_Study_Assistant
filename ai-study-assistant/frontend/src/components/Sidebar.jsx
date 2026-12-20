import { useEffect, useRef, useState } from "react";
import Icon from "./Icons";
import { displayName, initials } from "../utils/user";

import LanguageSwitch from "../i18n/LanguageSwitch";
import { useT } from "../i18n/useT";
import { msg } from "../i18n/language";
const STATUS_TEXT = {
  uploading: msg("Uploading…"),
  pending: msg("Processing…"),
  failed: msg("Processing failed"),
};

export default function Sidebar({
  view,
  onNavigate,
  conversations,
  conversationId,
  onNewChat,
  onSelectConversation,
  onDeleteConversation,
  uploads,
  documentId,
  onSelectDocument,
  onDeleteDocument,
  onFiles,
  profile,
  fallbackName,
  onLogout,
  onClose,
  isAdmin = false,
  isTeacher = false,
  showFamily = false,
  streak = null,
  library = [], // textbooks of the learner's grade (shared library); read-only
}) {
  const t = useT();
  const fileInput = useRef(null);
  const folderInput = useRef(null);
  const footRef = useRef(null);
  const [menuOpen, setMenuOpen] = useState(false);

  useEffect(() => {
    if (!menuOpen) return undefined;
    const onPointer = (e) => {
      if (footRef.current && !footRef.current.contains(e.target)) setMenuOpen(false);
    };
    const onKey = (e) => {
      if (e.key === "Escape") setMenuOpen(false);
    };
    document.addEventListener("pointerdown", onPointer);
    document.addEventListener("keydown", onKey);
    return () => {
      document.removeEventListener("pointerdown", onPointer);
      document.removeEventListener("keydown", onKey);
    };
  }, [menuOpen]);

  const name = displayName(profile, fallbackName);
  const go = (key) => {
    setMenuOpen(false);
    onNavigate(key);
  };

  return (
    <aside className="sidebar" aria-label={t("Sidebar")}>
      <div className="sb-head">
        <span className="brand">{t("AI Study Assistant")}</span>
        <button type="button" className="icon-btn sb-close" aria-label={t("Close sidebar")} onClick={onClose}>
          <Icon name="close" />
        </button>
      </div>

      <nav className="nav" aria-label={t("Features")}>
        <button
          type="button"
          className="nav-item"
          aria-current={view === "chat" && !conversationId ? "page" : undefined}
          onClick={() => {
            setMenuOpen(false);
            onNewChat();
          }}
        >
          <Icon name="plus" />
          {t("New chat")}
        </button>
        <button
          type="button"
          className="nav-item"
          aria-current={view === "quiz" ? "page" : undefined}
          onClick={() => go("quiz")}
        >
          <Icon name="quiz" />
          {t("Quiz")}
        </button>
        <button
          type="button"
          className="nav-item"
          aria-current={view === "exam" ? "page" : undefined}
          onClick={() => go("exam")}
        >
          <Icon name="exam" />
          {t("Exam prep")}
        </button>
        <button
          type="button"
          className="nav-item"
          aria-current={view === "speaking" ? "page" : undefined}
          onClick={() => go("speaking")}
        >
          <Icon name="mic" />
          {t("Speaking")}
        </button>
        <button
          type="button"
          className="nav-item"
          aria-current={view === "lecturer" ? "page" : undefined}
          onClick={() => go("lecturer")}
        >
          <Icon name="teacher" />
          {t("Lecturer")}
        </button>
        <button
          type="button"
          className="nav-item"
          aria-current={view === "practice" ? "page" : undefined}
          onClick={() => go("practice")}
        >
          <Icon name="code" />
          {t("Code practice")}
          {streak && streak.current > 0 && (
            <span className={`nav-streak${streak.today_done ? " is-lit" : ""}`} title={t("Practice streak")}>
              <Icon name="flame" size={14} />
              {streak.current}
            </span>
          )}
        </button>
        <button
          type="button"
          className="nav-item"
          aria-current={view === "achievements" ? "page" : undefined}
          onClick={() => go("achievements")}
        >
          <Icon name="trophy" />
          {t("Achievements")}
        </button>
        {isTeacher && (
          <button
            type="button"
            className="nav-item"
            aria-current={view === "teacher" ? "page" : undefined}
            onClick={() => go("teacher")}
          >
            <Icon name="book" />
            {t("Lớp của tôi")}
          </button>
        )}
        {showFamily && (
          <button
            type="button"
            className="nav-item"
            aria-current={view === "family" ? "page" : undefined}
            onClick={() => go("family")}
          >
            <Icon name="user" />
            {t("Family")}
          </button>
        )}
        {isAdmin && (
          <button
            type="button"
            className="nav-item"
            aria-current={view === "admin" ? "page" : undefined}
            onClick={() => go("admin")}
          >
            <Icon name="shield" />
            {t("Problem admin")}
          </button>
        )}
        {isAdmin && (
          <button
            type="button"
            className="nav-item"
            aria-current={view === "library" ? "page" : undefined}
            onClick={() => go("library")}
          >
            <Icon name="book" />
            {t("Textbook library")}
          </button>
        )}
        {isAdmin && (
          <button
            type="button"
            className="nav-item"
            aria-current={view === "school" ? "page" : undefined}
            onClick={() => go("school")}
          >
            <Icon name="user" />
            {t("Trường học")}
          </button>
        )}
      </nav>

      <div className="sb-section">
        <span>{t("Recent")}</span>
      </div>
      <div className={`doc-list${conversations.length === 0 ? " doc-list--empty" : ""}`}>
        {conversations.length === 0 ? (
          <p className="sb-hint">{t("Your conversations will appear here.")}</p>
        ) : (
          conversations.map((c) => (
            <div key={c.id} className="row">
              <button
                type="button"
                className="doc"
                aria-pressed={view === "chat" && conversationId === c.id}
                title={c.title}
                onClick={() => onSelectConversation(c.id)}
              >
                <span className="doc-body">
                  <span className="doc-name">{c.title}</span>
                </span>
              </button>
              <button
                type="button"
                className="row-del"
                aria-label={t("Delete conversation: {title}", { title: c.title })}
                title={t("Delete")}
                onClick={() => onDeleteConversation(c)}
              >
                <Icon name="trash" size={15} />
              </button>
            </div>
          ))
        )}
      </div>

      {library.length > 0 && (
        <>
          <div className="sb-section">
            <span>{t("Textbooks")}</span>
          </div>
          <div className="doc-list">
            {uploads.length === 0 && (
              // The "All documents" entry normally lives in the Documents list; without own uploads it goes here.
              <button
                type="button"
                className="doc"
                aria-pressed={documentId === null}
                onClick={() => onSelectDocument(null)}
              >
                <Icon name="folder" size={16} />
                <span className="doc-body">
                  <span className="doc-name">{t("All textbooks")}</span>
                </span>
              </button>
            )}
            {library.map((b) => (
              <div key={b.id} className="row">
                <button
                  type="button"
                  className="doc"
                  aria-pressed={documentId === b.id}
                  title={b.filename}
                  onClick={() => onSelectDocument(b.id)}
                >
                  <Icon name="book" size={16} />
                  <span className="doc-body">
                    <span className="doc-name">{b.filename}</span>
                    <span className="doc-meta">{b.subject_name}</span>
                  </span>
                </button>
              </div>
            ))}
          </div>
        </>
      )}

      <div className="sb-section">
        <span>{t("Documents")}</span>
        <button
          type="button"
          className="icon-btn"
          aria-label={t("Upload documents")}
          title={t("Upload documents")}
          onClick={() => fileInput.current?.click()}
        >
          <Icon name="plus" size={16} />
        </button>
      </div>

      <div className="doc-list">
        {uploads.length === 0 ? (
          <button type="button" className="sb-empty" onClick={() => fileInput.current?.click()}>
            {t("Upload PDF, DOCX, PPTX or Markdown files to ask questions and generate quizzes from their content.")}
          </button>
        ) : (
          <>
            <button
              type="button"
              className="doc"
              aria-pressed={documentId === null}
              onClick={() => onSelectDocument(null)}
            >
              <Icon name="folder" size={16} />
              <span className="doc-body">
                <span className="doc-name">{t("All documents")}</span>
              </span>
            </button>
            {uploads.map((u) => {
              const ready = u.status === "embedded";
              const busy = u.status === "uploading" || u.status === "pending";
              return (
                <div key={u.key} className="row">
                  <button
                    type="button"
                    className="doc"
                    aria-pressed={ready && documentId === u.id}
                    disabled={!ready}
                    title={u.name}
                    onClick={() => onSelectDocument(u.id)}
                  >
                    {busy ? <span className="spinner" style={{ marginTop: 4 }} /> : <Icon name="file" size={16} />}
                    <span className="doc-body">
                      <span className="doc-name">{u.name}</span>
                      {!ready && (
                        <span className={`doc-meta${u.status === "failed" ? " doc-meta--err" : ""}`}>
                          {u.status === "failed" && u.error ? u.error : t(STATUS_TEXT[u.status] || u.status)}
                        </span>
                      )}
                      {ready && u.shared && (
                        <span className="doc-meta">{t("Shared by")} {u.ownerName || "family"}</span>
                      )}
                    </span>
                  </button>
                  {u.status !== "uploading" && !u.shared && (
                    <button
                      type="button"
                      className="row-del"
                      aria-label={t("Delete document: {name}", { name: u.name })}
                      title={t("Delete")}
                      onClick={() => onDeleteDocument(u)}
                    >
                      <Icon name="trash" size={15} />
                    </button>
                  )}
                </div>
              );
            })}
          </>
        )}
        <button type="button" className="sb-link" onClick={() => folderInput.current?.click()}>
          {t("Upload a whole folder")}
        </button>
        <input
          ref={fileInput}
          type="file"
          multiple
          accept=".pdf,.docx,.pptx,.md"
          onChange={onFiles}
          hidden
        />
        <input ref={folderInput} type="file" multiple webkitdirectory="" onChange={onFiles} hidden />
      </div>

      <div className="sb-foot" ref={footRef}>
        {menuOpen && (
          <div className="menu" role="menu">
            {profile?.email && <div className="menu-email">{profile.email}</div>}
            <button type="button" role="menuitem" className="menu-item" onClick={() => go("profile")}>
              <Icon name="user" /> {t("Profile")}
            </button>
            <button type="button" role="menuitem" className="menu-item" onClick={() => go("settings")}>
              <Icon name="sliders" /> {t("Settings")}
            </button>
            <button
              type="button"
              role="menuitem"
              className="menu-item"
              onClick={() => {
                setMenuOpen(false);
                onLogout();
              }}
            >
              <Icon name="logout" /> {t("Log out")}
            </button>
          </div>
        )}
        <button
          type="button"
          className="user-btn"
          aria-haspopup="menu"
          aria-expanded={menuOpen}
          onClick={() => setMenuOpen((open) => !open)}
        >
          <span className="avatar">{initials(name)}</span>
          <span className="user-text">
            <span className="user-name">{name}</span>
            {profile?.username && profile.full_name && <span className="user-sub">@{profile.username}</span>}
          </span>
          <Icon name="updown" size={16} />
        </button>
        <LanguageSwitch className="sb-lang" />
      </div>
    </aside>
  );
}
