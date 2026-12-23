// Pictures inside a practice item's text (app/kids/math1.py): "[[shape:<kind>:<colour>:<variant>]]" draws a flat
// shape (kind: tron, vuong, tamgiac, chunhat, thoi, bauduc) and "[[clock:<hour>]]" a clock face showing that hour
// exactly. Kinds are letters only: "_" would be read as the item's gap.
// "[[hang:<animal>:<animal>…]]" draws animals in a row from left to right, on one line that never wraps (so "ngay bên
// phải" stays true on a narrow screen), each with its name under it.
// "[[khoi:<kind>:<colour>:<variant>]]" draws a solid (kind: lapphuong, hop) and "[[thuoc:<cm>:<colour>]]" a bar lying
// on a ruler from 0 to <cm> (lengths in xăng-ti-mét, Toán 1).
// "[[tau:<windows>:<wheels>]]" draws a train and "[[nha:<windows>]]" a house made of shapes, to count the shapes.
// `Figures` renders a text with any such tokens in it; an unknown token is left out rather than shown raw.

import { ANIMALS } from "./figures";

const TOKEN = /(\[\[[a-z_]+(?::[a-z0-9_]+)*\]\])/;
// Emoji standing together ("🍎🍎🍎"): wrapped, so kids.css can draw them bigger than the words around them.
const EMOJI = /((?:\p{Extended_Pictographic}(?:\uFE0F|\u200D|\p{Emoji_Modifier})*)+)/u;
const COLOURS = { do: "#ef5350", xanh: "#42a5f5", vang: "#ffca28", tim: "#ab47bc" };
const STROKE = { stroke: "#3b3355", strokeWidth: 4, strokeLinejoin: "round" };

function Shape({ kind, colour, variant, many }) {
  const fill = COLOURS[colour] || COLOURS.xanh;
  let body = null;
  if (kind === "tron") {
    const r = { nho: 40, vua: 52 }[variant] || 62;
    body = <circle cx="80" cy="80" r={r} fill={fill} {...STROKE} />;
  } else if (kind === "bauduc") {
    body =
      variant === "dung" ? (
        <ellipse cx="80" cy="80" rx="44" ry="70" fill={fill} {...STROKE} />
      ) : (
        <ellipse cx="80" cy="80" rx="72" ry="44" fill={fill} {...STROKE} />
      );
  } else if (kind === "vuong") {
    const side = { nho: 84, vua: 104 }[variant] || 124;
    const at = 80 - side / 2;
    body = <rect x={at} y={at} width={side} height={side} fill={fill} {...STROKE} />;
  } else if (kind === "chunhat") {
    const box = { dung: [50, 12, 60, 136], dai: [4, 58, 152, 44] }[variant] || [8, 45, 144, 70];
    body = <rect x={box[0]} y={box[1]} width={box[2]} height={box[3]} fill={fill} {...STROKE} />;
  } else if (kind === "thoi") {
    // Four equal sides, standing on a corner (as in Toán 1): a tall or a wide diamond.
    const points = variant === "dung" ? "80,6 128,80 80,154 32,80" : "6,80 80,34 154,80 80,126";
    body = <polygon points={points} fill={fill} {...STROKE} />;
  } else if (kind === "tamgiac") {
    const points = { deu: "80,14 148,136 12,136", vuong: "24,20 24,140 140,140", bet: "6,120 154,120 92,52" };
    body = <polygon points={points[variant] || points.deu} fill={fill} {...STROKE} />;
  }
  if (!body) return null;
  return (
    <svg className={`kid-figure${many ? " kid-figure--row" : ""}`} viewBox="0 0 160 160" role="img" aria-label="hình">
      {body}
    </svg>
  );
}

// A solid seen from the front, a little from above and from the right: front face, top face (lighter), side (darker).
function Block({ kind, colour, variant, many }) {
  const fill = COLOURS[colour] || COLOURS.xanh;
  const size = kind === "lapphuong" ? (variant === "nho" ? [64, 64, 28] : [84, 84, 36]) : variant === "dung" ? [56, 104, 28] : [112, 56, 30];
  const [w, h, d] = size;
  const x = (160 - w - d) / 2;
  const y = (160 - h - d) / 2;
  const front = `${x},${y + d} ${x + w},${y + d} ${x + w},${y + d + h} ${x},${y + d + h}`;
  const top = `${x},${y + d} ${x + d},${y} ${x + d + w},${y} ${x + w},${y + d}`;
  const side = `${x + w},${y + d} ${x + w + d},${y} ${x + w + d},${y + h} ${x + w},${y + d + h}`;
  return (
    <svg className={`kid-figure${many ? " kid-figure--row" : ""}`} viewBox="0 0 160 160" role="img" aria-label="khối">
      <polygon points={front} fill={fill} {...STROKE} />
      <polygon points={top} fill={fill} {...STROKE} />
      <polygon points={top} fill="#fff" opacity="0.4" />
      <polygon points={side} fill={fill} {...STROKE} />
      <polygon points={side} fill="#000" opacity="0.2" />
    </svg>
  );
}

// A bar of <cm> xăng-ti-mét lying on a ruler that starts at 0.
function Ruler({ cm, colour }) {
  const n = Number(cm);
  const unit = 20;
  const marks = Math.min(15, Math.max(10, n + 2));
  const width = marks * unit + 40;
  return (
    <svg className="kid-figure kid-figure--ruler" viewBox={`0 0 ${width} 100`} role="img" aria-label="thước kẻ">
      <rect x="20" y="12" width={n * unit} height="22" rx="6" fill={COLOURS[colour] || COLOURS.do} {...STROKE} strokeWidth="3" />
      <rect x="10" y="42" width={marks * unit + 20} height="50" rx="6" fill="#fff3c4" stroke="#3b3355" strokeWidth="3" />
      {Array.from({ length: marks + 1 }, (_, i) => (
        <g key={i}>
          <line x1={20 + i * unit} y1="42" x2={20 + i * unit} y2="58" stroke="#3b3355" strokeWidth="2.5" />
          <text x={20 + i * unit} y="78" textAnchor="middle" fontSize="15" fontWeight="700" fill="#3b3355">
            {i}
          </text>
        </g>
      ))}
    </svg>
  );
}

// Pictures made of shapes. The shapes drawn must be those of `picture_counts` in app/school/paper.py: every square has
// equal sides, every rectangle is clearly longer one way, and no two parts side by side make one more rectangle.
function Scene({ label, children }) {
  return (
    <svg className="kid-figure kid-figure--scene" viewBox="0 0 400 260" role="img" aria-label={label}>
      <g {...STROKE}>{children}</g>
    </svg>
  );
}

const upTo = (n) => Array.from({ length: Math.min(6, Number(n) || 0) }, (_, i) => i);

function Train({ windows, wheels }) {
  const gap = (250 - windows * 44) / (Number(windows) + 1);
  return (
    <Scene label="đoàn tàu">
      <polygon points="54,12 84,54 24,54" fill={COLOURS.do} />
      <rect x="36" y="54" width="36" height="36" fill={COLOURS.vang} />
      <rect x="20" y="90" width="250" height="110" fill={COLOURS.xanh} />
      <rect x="270" y="112" width="52" height="88" fill={COLOURS.tim} />
      <polygon points="322,116 322,196 366,156" fill={COLOURS.do} />
      {upTo(windows).map((i) => (
        <rect key={i} x={20 + gap + i * (44 + gap)} y="110" width="44" height="44" fill="#fffdf5" />
      ))}
      {upTo(wheels).map((i) => (
        <circle key={i} cx={20 + (302 / wheels) * (i + 0.5)} cy="222" r="22" fill={COLOURS.vang} />
      ))}
    </Scene>
  );
}

const WINDOW_X = { 1: [79], 2: [79, 241], 3: [53, 106, 241], 4: [53, 106, 214, 267] }; // beside the door

function House({ windows }) {
  return (
    <Scene label="ngôi nhà">
      <circle cx="366" cy="36" r="26" fill={COLOURS.vang} />
      <polygon points="180,14 344,112 16,112" fill={COLOURS.do} />
      <rect x="40" y="112" width="280" height="132" fill={COLOURS.xanh} />
      <rect x="158" y="156" width="44" height="88" fill={COLOURS.tim} />
      {(WINDOW_X[windows] || []).map((x) => (
        <rect key={x} x={x} y="146" width="40" height="40" fill="#fffdf5" />
      ))}
    </Scene>
  );
}

function Row({ animals }) {
  const list = animals.filter((a) => ANIMALS[a]);
  return (
    <span className="kid-row" role="img" aria-label={`Từ trái sang phải: ${list.map((a) => ANIMALS[a][1]).join(", ")}`}>
      <span className="kid-row-line">
        {list.map((a) => (
          <span key={a} className="kid-row-cell">
            <span className="kid-row-emoji">{ANIMALS[a][0]}</span>
            <span className="kid-row-name">{ANIMALS[a][1]}</span>
          </span>
        ))}
      </span>
      <span className="kid-row-sides">
        <span>⬅ bên trái</span>
        <span>bên phải ➡</span>
      </span>
    </span>
  );
}

function Clock({ hour, many }) {
  const h = Number(hour) % 12;
  const hourAngle = (h * 30 * Math.PI) / 180;
  const hx = 80 + 34 * Math.sin(hourAngle);
  const hy = 80 - 34 * Math.cos(hourAngle);
  return (
    <svg className={`kid-figure kid-figure--clock${many ? " kid-figure--row" : ""}`} viewBox="0 0 160 160" role="img" aria-label="đồng hồ">
      <circle cx="80" cy="80" r="72" fill="#fffdf5" stroke="#3b3355" strokeWidth="5" />
      {Array.from({ length: 12 }, (_, i) => {
        const n = i + 1;
        const a = (n * 30 * Math.PI) / 180;
        return (
          <text
            key={n}
            x={80 + 56 * Math.sin(a)}
            y={80 - 56 * Math.cos(a)}
            textAnchor="middle"
            dominantBaseline="central"
            fontSize="17"
            fontWeight="800"
            fill="#3b3355"
          >
            {n}
          </text>
        );
      })}
      {/* minute hand (long, on 12), then hour hand (short, thick) */}
      <line x1="80" y1="80" x2="80" y2="22" stroke="#42a5f5" strokeWidth="5" strokeLinecap="round" />
      <line x1="80" y1="80" x2={hx} y2={hy} stroke="#ef5350" strokeWidth="8" strokeLinecap="round" />
      <circle cx="80" cy="80" r="6" fill="#3b3355" />
    </svg>
  );
}

function Figure({ token, many }) {
  const [name, ...args] = token.slice(2, -2).split(":");
  if (name === "shape") return <Shape kind={args[0]} colour={args[1]} variant={args[2]} many={many} />;
  if (name === "clock") return <Clock hour={args[0]} many={many} />;
  if (name === "khoi") return <Block kind={args[0]} colour={args[1]} variant={args[2]} many={many} />;
  if (name === "hang") return <Row animals={args} />;
  if (name === "tau") return <Train windows={args[0]} wheels={args[1]} />;
  if (name === "nha") return <House windows={args[0]} />;
  if (name === "thuoc") return <Ruler cm={args[0]} colour={args[1]} />;
  return null;
}

function Words({ text }) {
  return text.split(EMOJI).map((part, i) => (i % 2 ? <span key={i} className="kid-emoji">{part}</span> : part));
}

// Several pictures in one text (a row of shapes to count) are drawn small, side by side.
export default function Figures({ text }) {
  const parts = (text || "").split(TOKEN);
  const many = parts.length > 3;
  return parts
    .map((part, i) => (i % 2 ? <Figure key={i} token={part} many={many} /> : <Words key={i} text={part} />));
}
