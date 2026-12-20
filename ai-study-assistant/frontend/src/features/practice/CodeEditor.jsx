import { Component, Suspense, lazy } from "react";

import { useT } from "../../i18n/useT";
const MonacoEditor = lazy(() => import("./MonacoEditor"));

// Plain textarea used while Monaco loads, or if it fails to load (very old browser, blocked worker...).
function PlainEditor({ value, onChange, onSubmit, readOnly, height }) {
  const t = useT();
  const onKeyDown = (e) => {
    if ((e.ctrlKey || e.metaKey) && e.key === "Enter") {
      e.preventDefault();
      onSubmit?.();
    } else if (e.key === "Tab" && !readOnly) {
      e.preventDefault();
      const { selectionStart: start, selectionEnd: end } = e.target;
      const next = `${value.slice(0, start)}    ${value.slice(end)}`;
      onChange(next);
      requestAnimationFrame(() => e.target.setSelectionRange(start + 4, start + 4));
    }
  };
  return (
    <textarea
      className="code-plain"
      style={{ height }}
      spellCheck={false}
      value={value}
      readOnly={readOnly}
      onChange={(e) => onChange(e.target.value)}
      onKeyDown={onKeyDown}
      aria-label={t("Python code editor")}
    />
  );
}

class EditorBoundary extends Component {
  constructor(props) {
    super(props);
    this.state = { failed: false };
  }

  static getDerivedStateFromError() {
    return { failed: true };
  }

  render() {
    return this.state.failed ? this.props.fallback : this.props.children;
  }
}

export default function CodeEditor(props) {
  const plain = <PlainEditor height={420} {...props} />;
  return (
    <div className="code-editor">
      <EditorBoundary fallback={plain}>
        <Suspense fallback={plain}>
          <MonacoEditor {...props} />
        </Suspense>
      </EditorBoundary>
    </div>
  );
}
