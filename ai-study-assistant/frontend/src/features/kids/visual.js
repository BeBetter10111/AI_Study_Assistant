// Which sums KidVisual.jsx can draw for lớp 1–2 (kept apart from the component for fast refresh).

const SUM_RE = /^\s*(\d{1,3})\s*([+−\-×x*:÷])\s*(\d{1,3})\s*$/;
const OPS = { "+": "add", "−": "sub", "-": "sub", "×": "mul", x: "mul", "*": "mul", ":": "div", "÷": "div" };

// {op, a, b} when the sum can be drawn (numbers within 100; tables within 10 × 10), else null.
export function pictureFor(q) {
  const m = SUM_RE.exec(q || "");
  if (!m) return null;
  const a = Number(m[1]);
  const b = Number(m[3]);
  const op = OPS[m[2]];
  if ((op === "add" || op === "sub") && a <= 100 && b <= 100) return { op, a, b };
  if (op === "mul" && a <= 10 && b <= 10) return { op, a, b };
  if (op === "div" && b >= 1 && b <= 10 && a <= 100 && a / b <= 10) return { op, a, b };
  return null;
}
