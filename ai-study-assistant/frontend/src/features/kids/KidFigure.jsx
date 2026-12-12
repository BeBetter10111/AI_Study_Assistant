// Pictures inside a practice item's text (app/kids/math1.py): "[[shape:<kind>:<colour>:<variant>]]" draws a flat
// shape (hình tròn, vuông, tam giác, chữ nhật) and "[[clock:<hour>]]" a clock face showing that hour exactly.
// `Figures` renders a text with any such tokens in it; an unknown token is left out rather than shown raw.

const TOKEN = /(\[\[[a-z_]+(?::[a-z0-9_]+)*\]\])/;
const COLOURS = { do: "#ef5350", xanh: "#42a5f5", vang: "#ffca28", tim: "#ab47bc" };
const STROKE = { stroke: "#3b3355", strokeWidth: 4, strokeLinejoin: "round" };

function Shape({ kind, colour, variant }) {
  const fill = COLOURS[colour] || COLOURS.xanh;
  let body = null;
  if (kind === "tron") {
    body = <circle cx="80" cy="80" r={variant === "nho" ? 40 : 62} fill={fill} {...STROKE} />;
  } else if (kind === "vuong") {
    const side = variant === "nho" ? 84 : 124;
    const at = 80 - side / 2;
    body = <rect x={at} y={at} width={side} height={side} fill={fill} {...STROKE} />;
  } else if (kind === "chu_nhat") {
    body =
      variant === "dung" ? (
        <rect x="50" y="12" width="60" height="136" fill={fill} {...STROKE} />
      ) : (
        <rect x="8" y="45" width="144" height="70" fill={fill} {...STROKE} />
      );
  } else if (kind === "tam_giac") {
    const points = { deu: "80,14 148,136 12,136", vuong: "24,20 24,140 140,140", bet: "6,120 154,120 92,52" };
    body = <polygon points={points[variant] || points.deu} fill={fill} {...STROKE} />;
  }
  if (!body) return null;
  return (
    <svg className="kid-figure" viewBox="0 0 160 160" role="img" aria-label="hình">
      {body}
    </svg>
  );
}

function Clock({ hour }) {
  const h = Number(hour) % 12;
  const hourAngle = (h * 30 * Math.PI) / 180;
  const hx = 80 + 34 * Math.sin(hourAngle);
  const hy = 80 - 34 * Math.cos(hourAngle);
  return (
    <svg className="kid-figure kid-figure--clock" viewBox="0 0 160 160" role="img" aria-label="đồng hồ">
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

function Figure({ token }) {
  const [name, ...args] = token.slice(2, -2).split(":");
  if (name === "shape") return <Shape kind={args[0]} colour={args[1]} variant={args[2]} />;
  if (name === "clock") return <Clock hour={args[0]} />;
  return null;
}

export default function Figures({ text }) {
  return (text || "")
    .split(TOKEN)
    .map((part, i) => (i % 2 ? <Figure key={i} token={part} /> : part))
    .filter((part) => part !== "");
}
