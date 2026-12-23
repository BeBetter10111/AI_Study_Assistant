import { useEffect } from "react";
import { createPortal } from "react-dom";
import FillLines from "../kids/FillLines";
import Figures from "../kids/KidFigure";
import "../kids/kids.css";
import { fmt } from "./labels";

const LETTERS = "ABCD";

// The test as a paper sheet, pictures included (the Word file has none). It is always in Vietnamese, like the test.
// Answers go in large marked places: circle a letter, circle Đ or S, write a number in the box.
export default function PrintSheet({ exam, onDone }) {
  useEffect(() => {
    document.body.classList.add("tc-printing");
    window.addEventListener("afterprint", onDone);
    const timer = setTimeout(() => window.print(), 100);
    return () => {
      clearTimeout(timer);
      window.removeEventListener("afterprint", onDone);
      document.body.classList.remove("tc-printing");
    };
  }, [onDone]);

  const labels = { name: "Họ và tên:", cls: "Lớp:", how: "Khoanh tròn chữ em chọn. Với câu điền số, viết số vào từng ô trống." };
  return createPortal(
    <div className="tc-sheet" lang="vi">
      <h1>{exam.title}</h1>
      <p className="tc-sheet-name">
        {labels.name} <span /> {labels.cls} <span className="is-short" />
      </p>
      <p>{labels.how}</p>
      {exam.passage && (
        <section>
          <h2>{exam.passage.title}</h2>
          <p>{exam.passage.text}</p>
        </section>
      )}
      {exam.items.map((it) => (
        <section key={it.no} className="tc-sheet-item">
          <div>
            <b>{`Câu ${it.no} (${fmt(it.points)} điểm).`}</b> <Figures text={it.question} />
          </div>
          {it.type === "mcq" && (
            <div className="tc-sheet-options">
              {it.options.map((o, i) => (
                <div key={i}>
                  <b className="tc-sheet-mark">{LETTERS[i]}</b> <Figures text={o} />
                </div>
              ))}
            </div>
          )}
          {it.type === "dung_sai" &&
            it.statements.map((s, i) => (
              <div key={i} className="tc-sheet-tf">
                <span>
                  {`${String.fromCharCode(97 + i)})`} <Figures text={s} />
                </span>
                <b className="tc-sheet-mark">{"Đ"}</b>
                <b className="tc-sheet-mark">{"S"}</b>
              </div>
            ))}
          {it.type === "dien_so" && <div className="tc-sheet-box" />}
          {it.type === "dien_nhieu" && <FillLines lines={it.statements} blank={() => <span className="tc-sheet-blank" />} />}
        </section>
      ))}
    </div>,
    document.body,
  );
}
