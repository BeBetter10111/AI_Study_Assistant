import { useEffect, useMemo, useState } from "react";
import { getDocumentMindmap, getErrorMessage } from "../../services/api";

import { useT } from "../../i18n/useT";
const LABEL_MAX = 26;
const PAD = 40;
const FRAME_W = 860; // layout frame (SVG user units); the viewBox is then fitted to what is actually used
const FRAME_H = 440;

const shorten = (s) => (s.length > LABEL_MAX ? `${s.slice(0, LABEL_MAX - 1).trimEnd()}…` : s);
const labelWidth = (s) => shorten(s).length * 6.6;

// Dependency-free force-directed layout (Fruchterman–Reingold), deterministic so the map does not jump between
// renders. Repulsion is stronger horizontally because labels are wide; a weak gravity keeps components together.
function forceLayout(nodes, edges) {
  const n = nodes.length;
  const pos = new Map();
  if (n === 0) return pos;
  const k = Math.sqrt((FRAME_W * FRAME_H) / n) * 0.55;
  const index = new Map(nodes.map((node, i) => [node.id, i]));
  const xs = new Float64Array(n);
  const ys = new Float64Array(n);
  nodes.forEach((_, i) => {
    const a = i * 2.399963; // golden angle spiral: an even, deterministic start
    const r = 18 * Math.sqrt(i + 1);
    xs[i] = r * Math.cos(a);
    ys[i] = r * Math.sin(a);
  });
  const links = edges
    .map((e) => [index.get(e.source), index.get(e.target)])
    .filter(([a, b]) => a !== undefined && b !== undefined && a !== b);

  let temp = k * 2;
  for (let iter = 0; iter < 320; iter += 1) {
    const dx = new Float64Array(n);
    const dy = new Float64Array(n);
    for (let i = 0; i < n; i += 1) {
      for (let j = i + 1; j < n; j += 1) {
        let vx = (xs[i] - xs[j]) / 2.2; // squash x: wide labels need more horizontal room
        let vy = ys[i] - ys[j];
        let d2 = vx * vx + vy * vy;
        if (d2 < 0.01) {
          vx = 0.1 * (i - j);
          vy = 0.1;
          d2 = vx * vx + vy * vy;
        }
        const f = (k * k) / d2;
        dx[i] += vx * f;
        dy[i] += vy * f;
        dx[j] -= vx * f;
        dy[j] -= vy * f;
      }
    }
    links.forEach(([a, b]) => {
      const vx = xs[a] - xs[b];
      const vy = ys[a] - ys[b];
      const d = Math.sqrt(vx * vx + vy * vy) || 0.01;
      const f = d / k;
      dx[a] -= vx * f;
      dy[a] -= vy * f;
      dx[b] += vx * f;
      dy[b] += vy * f;
    });
    for (let i = 0; i < n; i += 1) {
      dx[i] -= xs[i] * 0.04; // gravity towards the centre
      dy[i] -= ys[i] * 0.06;
      const len = Math.sqrt(dx[i] * dx[i] + dy[i] * dy[i]) || 1;
      const step = Math.min(len, temp);
      // Stay inside the frame: disconnected components otherwise drift apart and shrink the whole map.
      xs[i] = Math.max(-FRAME_W / 2, Math.min(FRAME_W / 2, xs[i] + (dx[i] / len) * step));
      ys[i] = Math.max(-FRAME_H / 2, Math.min(FRAME_H / 2, ys[i] + (dy[i] / len) * step));
    }
    temp = Math.max(1, temp * 0.97);
  }
  // Final pass: nudge apart nodes whose label boxes still overlap (separate along the axis of least overlap).
  const widths = nodes.map((node) => labelWidth(node.name) + 8);
  const LABEL_H = 30; // label line + node circle
  for (let pass = 0; pass < 80; pass += 1) {
    let moved = false;
    for (let i = 0; i < n; i += 1) {
      for (let j = i + 1; j < n; j += 1) {
        const ox = (widths[i] + widths[j]) / 2 - Math.abs(xs[i] - xs[j]);
        const oy = LABEL_H - Math.abs(ys[i] - ys[j]);
        if (ox <= 0 || oy <= 0) continue;
        moved = true;
        if (oy < ox) {
          const s = (ys[i] >= ys[j] ? 1 : -1) * (oy / 2 + 0.5);
          ys[i] += s;
          ys[j] -= s;
        } else {
          const s = (xs[i] >= xs[j] ? 1 : -1) * (ox / 2 + 0.5);
          xs[i] += s;
          xs[j] -= s;
        }
      }
    }
    if (!moved) break;
  }
  nodes.forEach((node, i) => pos.set(node.id, { x: xs[i], y: ys[i] }));
  return pos;
}

function fitViewBox(nodes, pos) {
  let minX = Infinity;
  let minY = Infinity;
  let maxX = -Infinity;
  let maxY = -Infinity;
  nodes.forEach((node) => {
    const p = pos.get(node.id);
    const half = labelWidth(node.name) / 2;
    minX = Math.min(minX, p.x - half);
    maxX = Math.max(maxX, p.x + half);
    minY = Math.min(minY, p.y - 28);
    maxY = Math.max(maxY, p.y + 16);
  });
  const w = Math.max(320, maxX - minX + PAD * 2);
  const h = Math.max(220, maxY - minY + PAD * 2);
  return { x: minX - PAD, y: minY - PAD, w, h };
}

export default function MindmapPanel({ documentId, onClose }) {
  const t = useT();
  const [state, setState] = useState({ loading: true, error: null, data: null });
  const [selected, setSelected] = useState(null);
  const [hovered, setHovered] = useState(null);

  useEffect(() => {
    let cancelled = false;
    getDocumentMindmap(documentId)
      .then((res) => !cancelled && setState({ loading: false, error: null, data: res.data }))
      .catch((err) =>
        !cancelled &&
        setState({ loading: false, error: getErrorMessage(err, t("Could not load the mind map.")), data: null })
      );
    return () => {
      cancelled = true;
    };
  }, [documentId, t]);

  const { nodes, edges } = state.data || { nodes: [], edges: [] };
  const stats = state.data?.stats || {};
  const degree = useMemo(() => {
    const d = new Map();
    edges.forEach((e) => {
      d.set(e.source, (d.get(e.source) || 0) + 1);
      d.set(e.target, (d.get(e.target) || 0) + 1);
    });
    return d;
  }, [edges]);
  const pos = useMemo(() => forceLayout(nodes, edges), [nodes, edges]);
  const box = useMemo(() => (nodes.length ? fitViewBox(nodes, pos) : { x: 0, y: 0, w: 1, h: 1 }), [nodes, pos]);
  const byId = useMemo(() => new Map(nodes.map((n) => [n.id, n])), [nodes]);

  const focus = selected || hovered;
  const related = useMemo(() => {
    if (!focus) return null;
    const ids = new Set([focus]);
    edges.forEach((e) => {
      if (e.source === focus) ids.add(e.target);
      if (e.target === focus) ids.add(e.source);
    });
    return ids;
  }, [focus, edges]);

  const selectedRelations = selected
    ? edges
        .filter((e) => e.source === selected || e.target === selected)
        .map((e) => `${byId.get(e.source)?.name} → ${e.relation.replace(/_/g, " ")} → ${byId.get(e.target)?.name}`)
    : [];

  return (
    <div className="mindmap" role="region" aria-label={t("Mind map")}>
      <div className="mindmap-head">
        <b>{t("Mind map")}</b>
        {state.data?.enabled && nodes.length > 0 && (
          <span className="mindmap-stats">
            {t("{nodes} key concepts · {edges} relationships", { nodes: nodes.length, edges: edges.length })}
            {stats.total_nodes > nodes.length ? t(" (of {n} extracted)", { n: stats.total_nodes }) : ""}
          </span>
        )}
        <button type="button" className="mindmap-close" onClick={onClose} aria-label={t("Close mind map")}>{t("×")}</button>
      </div>
      {state.loading && <p className="msg-extra">{t("Loading…")}</p>}
      {state.error && <p className="note note--err">{state.error}</p>}
      {state.data && !state.data.enabled && (
        <p className="msg-extra">The knowledge graph is disabled (set KG_ENABLED=true in the backend and re-upload the document).</p>
      )}
      {state.data?.enabled && nodes.length === 0 && (
        <p className="msg-extra">{t("No clear concept relationships were found in this document.")}</p>
      )}
      {nodes.length > 0 && (
        <div className="mindmap-canvas">
        {/* Drawn at natural size (1 unit = 1px) so labels stay readable; the canvas scrolls when the map is big. */}
        <svg viewBox={`${box.x} ${box.y} ${box.w} ${box.h}`} width={box.w} height={box.h} className="mindmap-svg"
             onClick={(ev) => ev.target === ev.currentTarget && setSelected(null)}>
          {edges.map((e) => {
            const a = pos.get(e.source);
            const b = pos.get(e.target);
            if (!a || !b) return null;
            const active = related && related.has(e.source) && related.has(e.target) && (e.source === focus || e.target === focus);
            return (
              <g key={e.id} className={`mindmap-link${active ? " is-active" : ""}${related && !active ? " is-dim" : ""}`}>
                <line x1={a.x} y1={a.y} x2={b.x} y2={b.y} className="mindmap-edge" />
                {active && (
                  <text x={(a.x + b.x) / 2} y={(a.y + b.y) / 2 - 4} textAnchor="middle" className="mindmap-rel">
                    {e.relation.replace(/_/g, " ")}
                  </text>
                )}
              </g>
            );
          })}
          {nodes.map((n) => {
            const p = pos.get(n.id);
            const dim = related && !related.has(n.id);
            const r = 5 + Math.min(7, (degree.get(n.id) || 0) * 1.5);
            return (
              <g
                key={n.id}
                className={`mindmap-item${dim ? " is-dim" : ""}${selected === n.id ? " is-sel" : ""}`}
                onClick={() => setSelected(selected === n.id ? null : n.id)}
                onMouseEnter={() => setHovered(n.id)}
                onMouseLeave={() => setHovered(null)}
              >
                <title>{n.name}</title>
                <circle cx={p.x} cy={p.y} r={r} className="mindmap-node" />
                <text x={p.x} y={p.y - r - 5} textAnchor="middle" className="mindmap-label">{shorten(n.name)}</text>
              </g>
            );
          })}
        </svg>
        </div>
      )}
      {selected && byId.get(selected) && (
        <div className="mindmap-detail">
          <b>{byId.get(selected).name}</b>
          {byId.get(selected).chunk_indices?.length > 0 &&
            t(" — appears in passages {list}", { list: byId.get(selected).chunk_indices.slice(0, 8).join(", ") })}
          {selectedRelations.length > 0 && (
            <ul>{selectedRelations.map((r) => <li key={r}>{r}</li>)}</ul>
          )}
        </div>
      )}
    </div>
  );
}
