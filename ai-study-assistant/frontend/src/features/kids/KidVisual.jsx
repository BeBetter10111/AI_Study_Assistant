// Hình minh hoạ (concrete → pictorial → abstract) for lớp 1–2: before the column method, a sum is seen as que tính
// — bundles of ten (bó 1 chục) and single sticks — or, for the tables, as equal groups of dots. The picture shows the
// numbers of the sum, never the result: the child still does the combining / taking away, the picture only makes the
// tens and units (and "đủ 10 que thì bó lại", "không đủ thì tháo 1 bó") visible. Which sums can be drawn: visual.js.

function Sticks({ n, label }) {
  const tens = Math.floor(n / 10);
  const units = n % 10;
  return (
    <figure className="kid-pic-num" aria-label={`${n}: ${tens} chục và ${units} đơn vị`}>
      <div className="kid-pic-sticks" aria-hidden="true">
        {Array.from({ length: tens }, (_, i) => (
          <span key={`t${i}`} className="kid-pic-bundle" title="1 bó = 10 que" />
        ))}
        {tens > 0 && units > 0 && <span className="kid-pic-gap" />}
        {Array.from({ length: units }, (_, i) => (
          <span key={`u${i}`} className="kid-pic-stick" />
        ))}
      </div>
      <figcaption>
        {label ? `${label}: ` : ""}
        <b>{n}</b> = {tens} bó chục và {units} que lẻ
      </figcaption>
    </figure>
  );
}

function Dots({ count }) {
  return (
    <span className="kid-pic-group" aria-hidden="true">
      {Array.from({ length: count }, (_, i) => (
        <span key={i} className="kid-pic-dot" />
      ))}
    </span>
  );
}

export default function NumberPicture({ op, a, b }) {
  if (op === "add") {
    const carry = (a % 10) + (b % 10) >= 10;
    return (
      <div className="kid-pic" role="img" aria-label={`Hình que tính cho ${a} cộng ${b}`}>
        <div className="kid-pic-row">
          <Sticks n={a} />
          <span className="kid-pic-op">+</span>
          <Sticks n={b} />
        </div>
        <p className="kid-pic-tip">
          👉 Gộp que lẻ với que lẻ, bó chục với bó chục.
          {carry ? " Que lẻ gộp lại đủ 10 que thì bó thành 1 bó chục nữa nhé!" : ""}
        </p>
      </div>
    );
  }
  if (op === "sub") {
    const borrow = a % 10 < b % 10;
    return (
      <div className="kid-pic" role="img" aria-label={`Hình que tính cho ${a} trừ ${b}`}>
        <div className="kid-pic-row">
          <Sticks n={a} label="Em có" />
        </div>
        <p className="kid-pic-tip">
          👉 Em bớt đi <b>{b}</b> que: {Math.floor(b / 10)} bó chục và {b % 10} que lẻ.
          {borrow ? ` Không đủ ${b % 10} que lẻ thì tháo 1 bó ra thành 10 que lẻ nhé!` : ""}
        </p>
      </div>
    );
  }
  if (op === "mul") {
    return (
      <div className="kid-pic" role="img" aria-label={`${b} nhóm, mỗi nhóm ${a} chấm`}>
        <div className="kid-pic-groups">
          {Array.from({ length: b }, (_, i) => (
            <Dots key={i} count={a} />
          ))}
        </div>
        <p className="kid-pic-tip">
          👉 {a} × {b} là <b>{b} nhóm</b>, mỗi nhóm <b>{a}</b> chấm. Em đếm thêm {a} cho mỗi nhóm nhé!
        </p>
      </div>
    );
  }
  return (
    <div className="kid-pic" role="img" aria-label={`${a} chấm, chia thành các nhóm ${b} chấm`}>
      <div className="kid-pic-groups">
        <Dots count={a} />
      </div>
      <p className="kid-pic-tip">
        👉 Có <b>{a}</b> chấm. Em khoanh mỗi nhóm <b>{b}</b> chấm (hoặc chia đều cho {b} bạn): được mấy nhóm?
      </p>
    </div>
  );
}
