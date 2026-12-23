import Figures from "./KidFigure";
import { blanksIn } from "./figures";

// The lines of a "điền nhiều ô" question: text and pictures, with `blank(n)` drawn at every "?" (n = 0, 1, 2… in
// reading order over all lines, the order of the answers).
export default function FillLines({ lines, blank }) {
  return (
    <div className="fill-lines">
      {(lines || []).map((line, i) => {
        const before = blanksIn(lines.slice(0, i));
        const parts = line.split("?");
        return (
          <div key={i} className="fill-line">
            {parts.map((part, j) => (
              <span key={j}>
                <Figures text={part} />
                {j < parts.length - 1 && blank(before + j)}
              </span>
            ))}
          </div>
        );
      })}
    </div>
  );
}
