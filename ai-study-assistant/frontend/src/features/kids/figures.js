// Data shared by the pictures of an item (KidFigure.jsx) and what is read aloud for them.

export const ANIMALS = {
  meo: ["🐱", "con mèo"],
  cho: ["🐶", "con chó"],
  tho: ["🐰", "con thỏ"],
  lon: ["🐷", "con lợn"],
  ga: ["🐔", "con gà"],
  ech: ["🐸", "con ếch"],
  khi: ["🐵", "con khỉ"],
  bo: ["🐮", "con bò"],
};

// What the voice says for a text with pictures: a row of animals by name ("con chó, con khỉ, con bò"), other
// pictures left out.
export const figureWords = (text) =>
  (text || "")
    .replace(/\[\[hang:([a-z:]+)\]\]/g, (_, codes) => ` ${codes.split(":").map((a) => ANIMALS[a]?.[1] || "").filter(Boolean).join(", ")}. `)
    .replace(/\[\[[^\]]*\]\]/g, " ")
    .replace(/\s+/g, " ")
    .trim();

// Blanks ("?") in the lines of a "điền nhiều ô" question.
export const blanksIn = (lines) => (lines || []).reduce((n, line) => n + line.split("?").length - 1, 0);
