// Minimal, safe Markdown renderer for problem statements and hints. Builds React elements (never innerHTML),
// so text written by the board or the AI cannot inject markup. Supports: headings, paragraphs, lists,
// fenced code blocks, `inline code`, **bold**, *italic* and $math$ (shown in italics).
const INLINE = /(`[^`]+`|\*\*[^*]+\*\*|\$[^$\n]+\$|\*[^*\n]+\*)/g;
const SCRIPT = /([_^])(\{[^}]*\}|[A-Za-z0-9]+)/g;

// "a_i", "10^5", "x_{i+1}" inside $...$ -> subscript / superscript.
function math(text, key) {
  const out = [];
  let last = 0;
  for (const m of text.matchAll(SCRIPT)) {
    if (m.index > last) out.push(text.slice(last, m.index));
    const body = m[2].replace(/^\{|\}$/g, "");
    out.push(m[1] === "_" ? <sub key={`${key}-${m.index}`}>{body}</sub> : <sup key={`${key}-${m.index}`}>{body}</sup>);
    last = m.index + m[0].length;
  }
  out.push(text.slice(last));
  return out;
}

function inline(text, keyPrefix) {
  return text.split(INLINE).map((part, i) => {
    const key = `${keyPrefix}-${i}`;
    if (!part) return null;
    if (part.startsWith("`") && part.endsWith("`") && part.length > 1) return <code key={key}>{part.slice(1, -1)}</code>;
    if (part.startsWith("**") && part.endsWith("**") && part.length > 4) return <strong key={key}>{part.slice(2, -2)}</strong>;
    if (part.startsWith("$") && part.endsWith("$") && part.length > 2) return <em key={key} className="md-math">{math(part.slice(1, -1), key)}</em>;
    if (part.startsWith("*") && part.endsWith("*") && part.length > 2) return <em key={key}>{part.slice(1, -1)}</em>;
    return part;
  });
}

function withBreaks(lines, keyPrefix) {
  return lines.flatMap((line, i) => (i === 0 ? inline(line, `${keyPrefix}-${i}`) : [<br key={`${keyPrefix}-br${i}`} />, ...inline(line, `${keyPrefix}-${i}`)]));
}

function parseBlocks(source) {
  const lines = (source || "").replace(/\r\n/g, "\n").split("\n");
  const blocks = [];
  let i = 0;
  while (i < lines.length) {
    const line = lines[i];
    if (line.trim().startsWith("```")) {
      const body = [];
      i += 1;
      while (i < lines.length && !lines[i].trim().startsWith("```")) body.push(lines[i++]);
      i += 1;
      blocks.push({ type: "code", text: body.join("\n") });
    } else if (/^#{1,4}\s/.test(line)) {
      const level = line.match(/^#+/)[0].length;
      blocks.push({ type: "heading", level, text: line.replace(/^#+\s*/, "") });
      i += 1;
    } else if (/^\s*([-*]|\d+\.)\s+/.test(line)) {
      const ordered = /^\s*\d+\./.test(line);
      const items = [];
      while (i < lines.length && /^\s*([-*]|\d+\.)\s+/.test(lines[i])) {
        items.push(lines[i].replace(/^\s*([-*]|\d+\.)\s+/, ""));
        i += 1;
      }
      blocks.push({ type: "list", ordered, items });
    } else if (!line.trim()) {
      i += 1;
    } else {
      const para = [];
      while (i < lines.length && lines[i].trim() && !lines[i].trim().startsWith("```")
             && !/^#{1,4}\s/.test(lines[i]) && !/^\s*([-*]|\d+\.)\s+/.test(lines[i])) {
        para.push(lines[i++]);
      }
      blocks.push({ type: "para", lines: para });
    }
  }
  return blocks;
}

export default function Markdown({ text, className = "" }) {
  return (
    <div className={`md ${className}`}>
      {parseBlocks(text).map((block, b) => {
        const key = `b${b}`;
        if (block.type === "code") return <pre key={key} className="md-pre"><code>{block.text}</code></pre>;
        if (block.type === "heading") {
          const Tag = `h${Math.min(6, block.level + 2)}`;
          return <Tag key={key} className="md-h">{inline(block.text, key)}</Tag>;
        }
        if (block.type === "list") {
          const Tag = block.ordered ? "ol" : "ul";
          return <Tag key={key}>{block.items.map((item, j) => <li key={`${key}-${j}`}>{inline(item, `${key}-${j}`)}</li>)}</Tag>;
        }
        return <p key={key}>{withBreaks(block.lines, key)}</p>;
      })}
    </div>
  );
}
