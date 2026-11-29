// Loaded lazily (React.lazy) so Monaco (~700 KB gzip) is only downloaded when a problem is opened.
// Monaco is bundled locally — no CDN — so the editor also works on an offline club network.
import { useEffect, useState } from "react";
import Editor, { loader } from "@monaco-editor/react";
// Core API + only the editing features a learner needs (find, comment toggle, brackets, folding, multi-cursor,
// word-based completion...). Importing `editor.main` would pull every language and feature (~3x larger).
import * as monaco from "monaco-editor/esm/vs/editor/editor.api";
import "monaco-editor/esm/vs/editor/contrib/find/browser/findController";
import "monaco-editor/esm/vs/editor/contrib/bracketMatching/browser/bracketMatching";
import "monaco-editor/esm/vs/editor/contrib/comment/browser/comment";
import "monaco-editor/esm/vs/editor/contrib/folding/browser/folding";
import "monaco-editor/esm/vs/editor/contrib/wordHighlighter/browser/wordHighlighter";
import "monaco-editor/esm/vs/editor/contrib/linesOperations/browser/linesOperations";
import "monaco-editor/esm/vs/editor/contrib/multicursor/browser/multicursor";
import "monaco-editor/esm/vs/editor/contrib/indentation/browser/indentation";
import "monaco-editor/esm/vs/editor/contrib/clipboard/browser/clipboard";
import "monaco-editor/esm/vs/editor/contrib/contextmenu/browser/contextmenu";
import "monaco-editor/esm/vs/editor/contrib/wordOperations/browser/wordOperations";
import "monaco-editor/esm/vs/editor/contrib/suggest/browser/suggestController";
import "monaco-editor/esm/vs/basic-languages/python/python.contribution";
import EditorWorker from "monaco-editor/esm/vs/editor/editor.worker?worker";

self.MonacoEnvironment = { getWorker: () => new EditorWorker() };
loader.config({ monaco });

const currentTheme = () => (document.documentElement.dataset.theme === "dark" ? "vs-dark" : "vs");

export default function MonacoEditor({ value, onChange, onSubmit, readOnly = false, height = 420 }) {
  const [theme, setTheme] = useState(currentTheme);

  // Follow the app's light/dark switch.
  useEffect(() => {
    const observer = new MutationObserver(() => setTheme(currentTheme()));
    observer.observe(document.documentElement, { attributes: true, attributeFilter: ["data-theme"] });
    return () => observer.disconnect();
  }, []);

  return (
    <Editor
      height={height}
      language="python"
      theme={theme}
      value={value}
      onChange={(v) => onChange(v ?? "")}
      onMount={(editor, m) => {
        editor.addCommand(m.KeyMod.CtrlCmd | m.KeyCode.Enter, () => onSubmit?.());
      }}
      options={{
        readOnly,
        fontSize: 14,
        minimap: { enabled: false },
        scrollBeyondLastLine: false,
        tabSize: 4,
        insertSpaces: true,
        automaticLayout: true,
        wordWrap: "on",
        renderLineHighlight: "line",
        padding: { top: 10, bottom: 10 },
      }}
    />
  );
}
