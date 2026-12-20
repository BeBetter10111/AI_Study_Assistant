import { useCallback, useEffect, useState } from "react";
import {
  getErrorMessage,
  getMe,
  setAuthToken,
  setUnauthorizedHandler,
  uploadDocument,
  getDocumentStatus,
  listDocuments,
  listLibrary,
  deleteDocument,
  listConversations,
  getConversation,
  deleteConversation,
  getClassCode,
  getFamilyDevice,
} from "./services/api";
import ChatWindow from "./features/chatbot/ChatWindow";
import QuizPlayer from "./features/quiz/QuizPlayer";
import LoginPage from "./features/auth/LoginPage";
import LanguageSwitch from "./i18n/LanguageSwitch";
import SignupPage from "./features/auth/SignupPage";
import ForgotPasswordPage from "./features/auth/ForgotPasswordPage";
import VerifyCodePage from "./features/auth/VerifyCodePage";
import ResetPasswordPage from "./features/auth/ResetPasswordPage";
import ProfilePage from "./features/profile/ProfilePage";
import SettingsPage from "./features/settings/SettingsPage";
import PracticePage from "./features/practice/PracticePage";
import ProblemPage from "./features/practice/ProblemPage";
import AchievementsPage from "./features/practice/AchievementsPage";
import ExamView from "./features/exam/ExamView";
import LecturerView from "./features/lecturer/LecturerView";
import SpeakingView from "./features/speaking/SpeakingView";
import ProblemAdminPage from "./features/admin/ProblemAdminPage";
import LibraryAdminPage from "./features/admin/LibraryAdminPage";
import { getStats, startPracticeSocket, stopPracticeSocket } from "./services/practice";
import Sidebar from "./components/Sidebar";
import ConfirmDialog from "./components/ConfirmDialog";
import Icon from "./components/Icons";
import KidApp from "./features/kids/KidApp";
import KidPicker from "./features/kids/KidPicker";
import FamilyPage from "./features/family/FamilyPage";
import SchoolAdminPage from "./features/admin/SchoolAdminPage";
import TeacherPage from "./features/teacher/TeacherPage";
import ClassPicker from "./features/kids/ClassPicker";
import { isPrimaryGrade } from "./features/kids/stars";

import { useT } from "./i18n/useT";
const UPLOAD_CONCURRENCY = 3;
const ALLOWED_EXT = /\.(pdf|docx|pptx|md)$/i;
const DONE_STATUSES = ["embedded", "failed"];
const EMPTY_LIBRARY = [];

// Screens available after login. Store the route in the URL hash (#/profile, #/practice/<slug>) so reloads stay
// on the same screen.
const VIEWS = [
  "chat", "quiz", "exam", "speaking", "lecturer", "profile", "settings", "practice", "achievements", "admin", "library",
  "family", "teacher", "school",
];
const PRACTICE_VIEWS = ["practice", "achievements"];
const readRoute = () => {
  const [name, ...rest] = window.location.hash.replace(/^#\/?/, "").split("/");
  const view = VIEWS.includes(name) ? name : "chat";
  let param = null;
  if (view === "practice" && rest.length && rest[0]) {
    try {
      param = decodeURIComponent(rest.join("/"));
    } catch {
      param = null;
    }
  }
  return { view, param };
};

// The server list is the source of truth; retain local-only items (uploading / failed uploads).
const mergeServerDocs = (prev, docs) => {
  const known = new Set(docs.map((d) => d.id));
  const local = prev.filter((u) => !u.id || !known.has(u.id));
  const server = docs.map((d) => ({
    key: d.id, id: d.id, name: d.filename, status: d.status, error: d.error || null,
    shared: !!d.shared, ownerName: d.owner_name || null,   // shared = a family member's document (read-only)
  }));
  return [...local, ...server];
};

// Convert server-stored messages to the format used by ChatWindow.
const toUiMessage = (m) =>
  m.role === "assistant"
    ? { role: "assistant", content: m.content, citations: m.citations || [], intent: m.intent, cached: m.cached }
    : { role: "user", content: m.content };

const AUTH_SCREEN = {
  LOGIN: "login",
  SIGNUP: "signup",
  FORGOT: "forgot",
  VERIFY: "verify",
  RESET: "reset",
  KIDS: "kids", // family device: "Ai đang học?" avatar + PIN sign-in
  CLASS: "class", // school device: class code, then avatar + PIN
};
// A school device opens on the class sign-in, a family device on the children's sign-in; otherwise the normal login.
const signInScreen = () =>
  getClassCode() ? AUTH_SCREEN.CLASS : getFamilyDevice() ? AUTH_SCREEN.KIDS : AUTH_SCREEN.LOGIN;

function Navigate({ to, onNavigate }) {
  useEffect(() => {
    onNavigate(to);
  }, [to, onNavigate]);
  return null;
}

export default function App() {
  const t = useT();
  const [userEmail, setUserEmail] = useState(() => {
    const savedToken = localStorage.getItem("auth_token");
    const savedEmail = localStorage.getItem("auth_email");
    if (savedToken && savedEmail) {
      setAuthToken(savedToken);
      return savedEmail;
    }
    return null;
  });
  const [authScreen, setAuthScreen] = useState(signInScreen);
  const [resetEmail, setResetEmail] = useState("");
  const [resetToken, setResetToken] = useState(null); 
  const [loginNotice, setLoginNotice] = useState(null);
  const [route, setRoute] = useState(readRoute);
  const view = route.view;
  const [practiceStats, setPracticeStats] = useState(null);
  const [navOpen, setNavOpen] = useState(false);
  const [confirmingLogout, setConfirmingLogout] = useState(false);
  const [pendingDelete, setPendingDelete] = useState(null); // {type: "document" | "conversation", id, name}
  const [notice, setNotice] = useState(null);
  const [conversations, setConversations] = useState([]);
  const [conversationId, setConversationId] = useState(null); // null = new conversation
  const [initialMessages, setInitialMessages] = useState([]);
  const [chatKey, setChatKey] = useState(0); // Changing this remounts ChatWindow with a different conversation.
  const [profile, setProfile] = useState(null);
  const [profileChecked, setProfileChecked] = useState(false); // true once /auth/me answered (or failed)
  // A grown-up passed the gate in the kids screen and opened the full app (for this session only).
  const [kidOverride, setKidOverride] = useState(false);
  const [documentId, setDocumentId] = useState(null);
  const [uploads, setUploads] = useState([]);
  const [loadedLibrary, setLoadedLibrary] = useState(null);
  const [quizTopic, setQuizTopic] = useState(""); // weak topic sent from exam mode to the quiz screen

  useEffect(() => {
    const onHash = () => setRoute(readRoute());
    window.addEventListener("hashchange", onHash);
    return () => window.removeEventListener("hashchange", onHash);
  }, []);

  const navigate = (next) => {
    setNavOpen(false);
    window.location.hash = `/${next}`;
  };

  // Expired / revoked token (e.g. after changing the password elsewhere): return to the login screen.
  const expireSession = useCallback(() => {
    setPracticeStats(null);
    setAuthToken(null);
    localStorage.removeItem("auth_token");
    localStorage.removeItem("auth_email");
    setUserEmail(null);
    setProfile(null);
    setDocumentId(null);
    setUploads([]);
    setConversations([]);
    setConversationId(null);
    setInitialMessages([]);
    setChatKey((k) => k + 1);
    setResetToken(null);
    setLoginNotice(t("Your session has expired. Please log in again."));
    setAuthScreen(signInScreen());
  }, [t]);

  // A teacher who opens the app without a page in the address lands on their class.
  const role = (profile?.role || "").toLowerCase();
  useEffect(() => {
    if (role === "teacher" && !window.location.hash.replace(/^#\/?/, "")) window.location.hash = "/teacher";
  }, [role]);

  useEffect(() => {
    setUnauthorizedHandler(expireSession);
    return () => setUnauthorizedHandler(null);
  }, [expireSession]);

  // Fetch the real profile (name, email, etc.) after login. The /auth/* endpoint is outside the shared 401 interceptor,
  // so handle a 401 here separately: the token is no longer valid -> return to the login screen.
  useEffect(() => {
    if (!userEmail) return undefined;
    let cancelled = false;
    setProfileChecked(false);
    getMe()
      .then((res) => {
        if (!cancelled) setProfile(res.data);
      })
      .catch((err) => {
        if (!cancelled && err?.response?.status === 401) expireSession();
      })
      .finally(() => {
        if (!cancelled) setProfileChecked(true);
      });
    return () => {
      cancelled = true;
    };
  }, [userEmail, expireSession]);

  // A password change revokes the old token: accept the new token and preserve "Remember me" if enabled.
  const handlePasswordChanged = (token) => {
    setAuthToken(token);
    if (localStorage.getItem("auth_token")) localStorage.setItem("auth_token", token);
  };

  const handleAuthenticated = (email, token) => {
    if (token) setAuthToken(token);
    setUserEmail(email);
  };

  const goLogin = (notice = null) => {
    setLoginNotice(notice);
    setResetToken(null);
    setAuthScreen(AUTH_SCREEN.LOGIN);
  };

  const goSignup = () => {
    setResetToken(null);
    setAuthScreen(AUTH_SCREEN.SIGNUP);
  };

  const handleResetSuccess = () => {
    setAuthToken(null);
    localStorage.removeItem("auth_token");
    localStorage.removeItem("auth_email");
    goLogin(t("Your password has been updated. Please log in with your new password."));
  };

  // Forget everything of the signed-in account (logout, or switching between a parent and a child).
  const clearSession = () => {
    setPracticeStats(null);
    setProfile(null);
    setProfileChecked(false);
    setDocumentId(null);
    setUploads([]);
    setLoadedLibrary(null);
    setConversations([]);
    setConversationId(null);
    setInitialMessages([]);
    setChatKey((k) => k + 1);
    setNavOpen(false);
    setConfirmingLogout(false);
    setPendingDelete(null);
    setKidOverride(false);
  };

  const handleLogout = () => {
    clearSession();
    setAuthToken(null);
    localStorage.removeItem("auth_token");
    localStorage.removeItem("auth_email");
    setUserEmail(null);
    setLoginNotice(null);
    setResetToken(null);
    setAuthScreen(signInScreen());
  };

  // Family accounts. `label` only has to change between accounts (it re-runs the per-account loaders).
  // persist=true keeps the session after a reload: right for a child on the family device, wrong for a parent who
  // unlocked from the child's screen (a reload must not leave the child in the parent's account).
  const switchAccount = (label, token, persist) => {
    clearSession();
    setAuthToken(token);
    if (persist) {
      localStorage.setItem("auth_token", token);
      localStorage.setItem("auth_email", label);
    } else {
      localStorage.removeItem("auth_token");
      localStorage.removeItem("auth_email");
    }
    setUserEmail(label);
  };
  const handToChild = (child, token) => switchAccount(`child:${child.id}`, token, true);
  const switchToParent = (token) => {
    switchAccount(`parent:${Date.now()}`, token, false);
    navigate("family");
  };

  const updateUpload = (key, patch) =>
    setUploads((prev) => prev.map((u) => (u.key === key ? { ...u, ...patch } : u)));

  const handleFilesChange = async (event) => {
    const files = Array.from(event.target.files || []).filter((f) =>
      ALLOWED_EXT.test(f.name)
    );
    event.target.value = ""; 
    if (!files.length) return;

    const stamp = Date.now();
    const items = files.map((file, i) => ({
      key: `${stamp}-${i}-${file.name}`,
      file,
      name: file.name,
    }));
    setUploads((prev) => [ ...items.map(({ key, name }) => ({ key, name, id: null, status: "uploading", error: null })),
      ...prev,
    ]);

    let next = 0;
    const worker = async () => {
      while (next < items.length) {
        const item = items[next++];
        try {
          const res = await uploadDocument(item.file);
          updateUpload(item.key, { id: res.data.document_id, status: res.data.status });
        } catch (err) {
          updateUpload(item.key, {
            status: "failed",
            error: getErrorMessage(err, t("Failed to upload file.")),
          });
        }
      }
    };
    await Promise.all(
      Array.from({ length: Math.min(UPLOAD_CONCURRENCY, items.length) }, worker)
    );
  };

  const refreshConversations = useCallback(async () => {
    try {
      const res = await listConversations();
      setConversations(res.data);
    } catch {
      /* The list is only a convenience; the next action will retry. */
    }
  }, []);

  // After login (or a page reload), restore documents and conversations saved on the server.
  useEffect(() => {
    if (!userEmail) return undefined;
    let cancelled = false;
    listDocuments()
      .then((res) => {
        if (!cancelled) setUploads((prev) => mergeServerDocs(prev, res.data));
      })
      .catch(() => {
        /* Keep the current list unchanged. */
      });
    refreshConversations();
    return () => {
      cancelled = true;
    };
  }, [userEmail, refreshConversations]);

  // Shared textbook library: learners (profile has a grade) see the books of their grade and series. Reload when
  // the grade or series changes in the profile.
  const learnerGrade = profile?.grade_level ?? null;
  const learnerSeries = profile?.textbook_series ?? null;
  const libraryScope = userEmail && learnerGrade ? JSON.stringify([userEmail, learnerGrade, learnerSeries]) : null;
  const library = loadedLibrary?.scope === libraryScope ? loadedLibrary.books : EMPTY_LIBRARY;
  useEffect(() => {
    if (!libraryScope) return undefined;
    let cancelled = false;
    listLibrary()
      .then((res) => {
        if (!cancelled) setLoadedLibrary({ scope: libraryScope, books: res.data });
      })
      .catch(() => {
        /* The library is optional. */
      });
    return () => {
      cancelled = true;
    };
  }, [libraryScope]);

  // A selected textbook that is no longer visible (grade/series changed) must not stay as the chat scope.
  useEffect(() => {
    if (documentId && !uploads.some((u) => u.id === documentId) && !library.some((b) => b.id === documentId)) {
      setDocumentId(null);
    }
  }, [documentId, uploads, library]);

  // Practice room: live verdict socket for the whole session + streak/level stats for the header and sidebar.
  const refreshStats = useCallback(() => {
    getStats()
      .then((res) => setPracticeStats(res.data))
      .catch(() => {
        /* the practice room is optional: keep the previous numbers */
      });
  }, []);

  useEffect(() => {
    if (!userEmail) return undefined;
    startPracticeSocket();
    refreshStats();
    return () => stopPracticeSocket();
  }, [userEmail, refreshStats]);

  useEffect(() => {
    if (userEmail && PRACTICE_VIEWS.includes(view)) refreshStats();
  }, [userEmail, view, refreshStats]);

  useEffect(() => {
    if (!notice) return undefined;
    const timer = setTimeout(() => setNotice(null), 6000);
    return () => clearTimeout(timer);
  }, [notice]);

  const startNewChat = () => {
    setConversationId(null);
    setInitialMessages([]);
    setChatKey((k) => k + 1);
    navigate("chat");
  };

  const selectConversation = async (id) => {
    navigate("chat");
    if (id === conversationId) return;
    try {
      const res = await getConversation(id);
      setInitialMessages(res.data.messages.map(toUiMessage));
      setConversationId(id);
      setDocumentId(res.data.document_id || null);
      setChatKey((k) => k + 1);
    } catch (err) {
      setNotice(getErrorMessage(err, t("Couldn't open this conversation.")));
      refreshConversations();
    }
  };

  const requestDeleteDocument = (u) => {
    if (!u.id) {
      // Item not yet on the server (upload failed): just remove it from the list.
      setUploads((prev) => prev.filter((x) => x.key !== u.key));
      return;
    }
    setPendingDelete({ type: "document", id: u.id, name: u.name });
  };

  const requestDeleteConversation = (c) =>
    setPendingDelete({ type: "conversation", id: c.id, name: c.title });

  const confirmDelete = async () => {
    const target = pendingDelete;
    setPendingDelete(null);
    if (!target) return;
    try {
      if (target.type === "document") {
        await deleteDocument(target.id);
        setUploads((prev) => prev.filter((u) => u.id !== target.id));
        if (documentId === target.id) setDocumentId(null);
      } else {
        await deleteConversation(target.id);
        setConversations((prev) => prev.filter((c) => c.id !== target.id));
        if (conversationId === target.id) startNewChat();
      }
    } catch (err) {
      setNotice(getErrorMessage(err, t("Couldn't delete. Please try again.")));
    }
  };

  useEffect(() => {
    const pending = uploads.filter((u) => u.id && !DONE_STATUSES.includes(u.status));
    if (!pending.length) return undefined;
    const timer = setInterval(() => {
      pending.forEach(async (u) => {
        try {
          const res = await getDocumentStatus(u.id);
          if (res.data.status !== u.status) {
            updateUpload(u.key, { status: res.data.status, error: res.data.error || null });
          }
        } catch {
          /* try again on the next tick */
        }
      });
    }, 3000);
    return () => clearInterval(timer);
  }, [uploads]);


  if (!userEmail) {
    const authPage = renderAuthScreen();
    // The children's sign-in screens are always Vietnamese; the grown-up ones get the VI | EN switch.
    if (authScreen === AUTH_SCREEN.KIDS || authScreen === AUTH_SCREEN.CLASS) return authPage;
    return (
      <>
        {authPage}
        <LanguageSwitch className="auth-lang" />
      </>
    );
  }

  function renderAuthScreen() {
    switch (authScreen) {
      case AUTH_SCREEN.SIGNUP:
        return (
          <SignupPage
            onGoLogin={(notice, email) => {
              if (email) setResetEmail(email);
              goLogin(notice);
            }}
          />
        );

      case AUTH_SCREEN.FORGOT:
        return (
          <ForgotPasswordPage
            initialEmail={resetEmail}
            onCodeSent={(email) => {
              setResetEmail(email);
              setAuthScreen(AUTH_SCREEN.VERIFY);
            }}
            onGoLogin={() => goLogin()}
            onGoSignup={goSignup}
          />
        );

      case AUTH_SCREEN.VERIFY:
        if (!resetEmail) return <Navigate to={AUTH_SCREEN.FORGOT} onNavigate={setAuthScreen} />;
        return (
          <VerifyCodePage
            email={resetEmail}
            onVerified={(token) => {
              setResetToken(token);
              setAuthScreen(AUTH_SCREEN.RESET);
            }}
            onChangeEmail={() => setAuthScreen(AUTH_SCREEN.FORGOT)}
            onGoLogin={() => goLogin()}
            onGoSignup={goSignup}
          />
        );

      case AUTH_SCREEN.RESET:
        if (!resetToken) return <Navigate to={AUTH_SCREEN.FORGOT} onNavigate={setAuthScreen} />;
        return (
          <ResetPasswordPage
            resetToken={resetToken}
            onSuccess={handleResetSuccess}
            onSessionExpired={() => {
              setResetToken(null);
              setAuthScreen(AUTH_SCREEN.FORGOT);
            }}
            onGoLogin={() => goLogin()}
            onGoSignup={goSignup}
          />
        );

      case AUTH_SCREEN.CLASS:
        return (
          <ClassPicker onSignedIn={handleAuthenticated} onAdultLogin={() => setAuthScreen(AUTH_SCREEN.LOGIN)} />
        );

      case AUTH_SCREEN.KIDS:
        return (
          <KidPicker
            onChildSignedIn={handleAuthenticated}
            onAdultLogin={() => setAuthScreen(AUTH_SCREEN.LOGIN)}
          />
        );

      default:
        return (
          <LoginPage
            key={loginNotice || "login"}
            onAuthenticated={handleAuthenticated}
            onGoSignup={goSignup}
            onGoClass={() => setAuthScreen(AUTH_SCREEN.CLASS)}
            onGoForgot={() => {
              setLoginNotice(null);
              setAuthScreen(AUTH_SCREEN.FORGOT);
            }}
            notice={loginNotice}
            initialIdentifier={loginNotice ? resetEmail : ""}
          />
        );
    }
  }

  // Wait for the profile before choosing a layout, so a child never sees the adult screen flash by.
  if (!profileChecked && !profile) {
    return <div className="boot" aria-busy="true" />;
  }

  // Primary-school learners (grade 1–5) get the kids screen: big buttons, Vietnamese, hints instead of answers.
  const kidMode = isPrimaryGrade(profile?.grade_level);
  if (kidMode && (!kidOverride || profile?.is_child)) {
    return (
      <>
        <KidApp
          profile={profile}
          library={library}
          onLogout={handleLogout}
          onOpenFullApp={() => {
            setKidOverride(true);
            navigate("profile");
          }}
          onSwitchToParent={switchToParent}
          onSwitchChild={handleLogout}
        />
        {notice && (
          <div className="toast" role="alert">
            {notice}
          </div>
        )}
      </>
    );
  }

  const scopeName = documentId
    ? uploads.find((u) => u.id === documentId)?.name || library.find((b) => b.id === documentId)?.filename
    : null;
  const isAdmin = (profile?.role || "").toLowerCase() === "admin";
  const isTeacher = (profile?.role || "").toLowerCase() === "teacher";
  // Adults manage children; a school learner or a child account does not.
  const canManageFamily = Boolean(profile) && profile.grade_level == null && !profile.is_child;
  const openProblem = (slug) => navigate(`practice/${encodeURIComponent(slug)}`);
  const scopeLabel = scopeName || t("All documents");

  return (
    <div className="app" data-nav={navOpen ? "open" : "closed"}>
      <Sidebar
        view={view}
        onNavigate={navigate}
        conversations={conversations}
        conversationId={conversationId}
        onNewChat={() => {
          startNewChat();
          setNavOpen(false);
        }}
        onSelectConversation={(id) => {
          selectConversation(id);
          setNavOpen(false);
        }}
        onDeleteConversation={requestDeleteConversation}
        uploads={uploads}
        documentId={documentId}
        onSelectDocument={(id) => {
          setDocumentId(id);
          setNavOpen(false);
        }}
        onDeleteDocument={requestDeleteDocument}
        onFiles={handleFilesChange}
        profile={profile}
        fallbackName={userEmail}
        onLogout={() => setConfirmingLogout(true)}
        onClose={() => setNavOpen(false)}
        isAdmin={isAdmin}
        isTeacher={isTeacher}
        showFamily={canManageFamily}
        streak={practiceStats?.streak}
        library={library}
      />
      <div className="scrim" onClick={() => setNavOpen(false)} />
      {kidMode && !profile?.is_child && (
        // A grown-up opened the full app from the kids screen: one tap goes back before handing the device over.
        <button type="button" className="kid-return" onClick={() => setKidOverride(false)}>
          {t("🧒 Back to kids screen")}
        </button>
      )}

      <div className="main">
        <div className="topbar">
          <button
            type="button"
            className="icon-btn"
            aria-label={t("Open sidebar")}
            onClick={() => setNavOpen(true)}
          >
            <Icon name="menu" size={20} />
          </button>
          <span className="brand">{t("AI Study Assistant")}</span>
        </div>

        {/* Keep Q&A / Quiz in memory so their content is preserved when navigating between pages. */}
        <main className="view view--chat" hidden={view !== "chat"}>
          <ChatWindow
            key={chatKey}
            documentId={documentId}
            scopeLabel={scopeLabel}
            hasDocuments={uploads.length > 0 || library.length > 0}
            conversationId={conversationId}
            initialMessages={initialMessages}
            onConversationCreated={setConversationId}
            onActivity={refreshConversations}
          />
        </main>
        <main className="view" hidden={view !== "quiz"}>
          <QuizPlayer documentId={documentId} scopeLabel={scopeLabel} prefillTopic={quizTopic} />
        </main>
        <main className="view" hidden={view !== "exam"}>
          <ExamView
            documentId={documentId}
            scopeLabel={scopeLabel}
            onPracticeTopic={(topic) => {
              setQuizTopic(topic);
              navigate("quiz");
            }}
          />
        </main>
        {view === "speaking" && (
          <main className="view">
            <SpeakingView />
          </main>
        )}
        <main className="view" hidden={view !== "lecturer"}>
          <LecturerView documentId={documentId} scopeLabel={scopeLabel} />
        </main>
        {view === "practice" && (
          <main className="view">
            {route.param ? (
              <ProblemPage
                key={route.param}
                slug={route.param}
                onBack={() => navigate("practice")}
                onStatsChanged={refreshStats}
              />
            ) : (
              <PracticePage stats={practiceStats} onOpenProblem={openProblem} />
            )}
          </main>
        )}
        {view === "achievements" && (
          <main className="view">
            <AchievementsPage stats={practiceStats} />
          </main>
        )}
        {view === "admin" && (
          <main className="view">
            {isAdmin ? (
              <ProblemAdminPage onTryProblem={openProblem} />
            ) : (
              <div className="page">
                <p className="page-sub">{profile ? t("This page is for administrators only.") : t("Loading…")}</p>
              </div>
            )}
          </main>
        )}
        {view === "library" && (
          <main className="view">
            {isAdmin ? (
              <LibraryAdminPage />
            ) : (
              <div className="page">
                <p className="page-sub">{profile ? t("This page is for administrators only.") : t("Loading…")}</p>
              </div>
            )}
          </main>
        )}
        {view === "teacher" && (
          <main className="view">
            {isTeacher ? (
              <TeacherPage />
            ) : (
              <div className="page">
                <p className="page-sub">{profile ? t("Trang này dành cho giáo viên.") : t("Loading…")}</p>
              </div>
            )}
          </main>
        )}
        {view === "school" && (
          <main className="view">
            {isAdmin ? (
              <SchoolAdminPage />
            ) : (
              <div className="page">
                <p className="page-sub">{profile ? t("This page is for administrators only.") : t("Loading…")}</p>
              </div>
            )}
          </main>
        )}
        {view === "family" && (
          <main className="view">
            {canManageFamily ? (
              <FamilyPage onHandToChild={handToChild} />
            ) : (
              <div className="page">
                <p className="page-sub">{profile ? t("The Family page is for parent accounts.") : t("Loading…")}</p>
              </div>
            )}
          </main>
        )}
        {view === "profile" && (
          <main className="view">
            <ProfilePage profile={profile} onUpdated={setProfile} />
          </main>
        )}
        {view === "settings" && (
          <main className="view">
            <SettingsPage
              profile={profile}
              onPasswordChanged={handlePasswordChanged}
              onLogout={() => setConfirmingLogout(true)}
            />
          </main>
        )}
      </div>

      {confirmingLogout && (
        <ConfirmDialog
          title={t("Log out?")}
          message={t("You'll need to log in again to continue. Your documents and conversations are saved.")}
          confirmLabel={t("Log out")}
          danger
          onConfirm={handleLogout}
          onCancel={() => setConfirmingLogout(false)}
        />
      )}

      {pendingDelete && (
        <ConfirmDialog
          title={pendingDelete.type === "document" ? t("Delete document?") : t("Delete conversation?")}
          message={
            pendingDelete.type === "document"
              ? t("“{name}” will be deleted along with all of its processed data. This can't be undone. Your chat history and quizzes are kept.", { name: pendingDelete.name })
              : t("All messages in “{name}” will be deleted. This can't be undone.", { name: pendingDelete.name })
          }
          confirmLabel="Delete"
          danger
          onConfirm={confirmDelete}
          onCancel={() => setPendingDelete(null)}
        />
      )}

      {notice && (
        <div className="toast" role="alert">
          {notice}
        </div>
      )}
    </div>
  );
}
