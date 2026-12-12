// Pictures inside a practice item's text (app/kids/math1.py): "[[shape:<kind>:<colour>:<variant>]]" draws a flat
// shape (kind: tron, vuong, tamgiac, chunhat, thoi, bauduc) and "[[clock:<hour>]]" a clock face showing that hour
// exactly. Kinds are letters only: "_" would be read as the item's gap.
// `Figures` renders a text with any such tokens in it; an unknown token is left out rather than shown raw.

const TOKEN = /(\[\[[a-z_]+(?::[a-z0-9_]+)*\]\])/;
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
  return null;
}

// Several pictures in one text (a row of shapes to count) are drawn small, side by side.
export default function Figures({ text }) {
  const parts = (text || "").split(TOKEN);
  const many = parts.length > 3;
  return parts
    .map((part, i) => (i % 2 ? <Figure key={i} token={part} many={many} /> : part))
    .filter((part) => part !== "");
}
