// Check the interface translations (src/i18n): `npm run lint:i18n`.
//
// 1. Every t("…") / msg("…") text needs an entry in the other language: Vietnamese text in en.js, English text in vi.js.
// 2. Visible text left out of t() in the grown-up screens (the children's screens, features/kids, are always
//    Vietnamese and are not checked): JSX text, and placeholder / title / aria-label / alt attributes.
// Exit code 1 when something is missing, so CI can run it.
import { readFileSync, readdirSync, statSync } from "node:fs";
import { join, relative } from "node:path";
import { fileURLToPath } from "node:url";

const SRC = fileURLToPath(new URL("../src", import.meta.url));
const SKIP = [/features[\\/]kids[\\/]/, /[\\/]i18n[\\/]/];
// Text that stays as it is in both languages (names, units, symbols).
const KEEP = new Set(["AI Study Assistant", "E-mail", "PIN", "PIN:", "Quiz", "Mindmap", "OK", "Markdown", "PDF", "DOCX", "PPTX"]);
const VIETNAMESE = /[ăâđêôơưáàảãạấầẩẫậắằẳẵặéèẻẽẹếềểễệíìỉĩịóòỏõọốồổỗộớờởỡợúùủũụứừửữựýỳỷỹỵ]/i;
const LETTERS = /[A-Za-zÀ-ỹĐđ]{2,}/;

const files = [];
const walk = (dir) => {
  for (const name of readdirSync(dir)) {
    const path = join(dir, name);
    if (statSync(path).isDirectory()) walk(path);
    else if (/\.(jsx?|mjs)$/.test(name) && !SKIP.some((re) => re.test(path))) files.push(path);
  }
};
walk(SRC);

const load = async (name) => (await import(new URL(`../src/i18n/${name}.js`, import.meta.url))).default;
const vi = await load("vi");
const en = await load("en");

const unescape = (s) => s.replace(/\\n/g, "\n").replace(/\\(["\\])/g, "$1");
const keys = new Map(); // text -> first place used
const leftovers = [];
const lineOf = (src, index) => src.slice(0, index).split("\n").length;

for (const file of files) {
  const src = readFileSync(file, "utf8");
  const rel = relative(SRC, file);
  for (const m of src.matchAll(/(?<![\w.])(?:t\(|tr\(|msg\(|translate\([^,()]*(?:\(\))?,)\s*"((?:[^"\\]|\\.)*)"/g)) {
    const text = unescape(m[1]);
    if (!keys.has(text)) keys.set(text, `${rel}:${lineOf(src, m.index)}`);
  }
  // JSX text between a tag and the next tag or expression
  for (const m of src.matchAll(/(<\/?[A-Za-z][^<>]*?[^=\s-]>|<>)([^<>{}]+)(?=<[/A-Za-z]|\{)/g)) {
    const text = m[2].trim();
    if (!LETTERS.test(text) || KEEP.has(text) || /[;=`]|=>|&&/.test(text)) continue;
    leftovers.push(`${rel}:${lineOf(src, m.index + m[1].length)}  text  ${text.replace(/\s+/g, " ").slice(0, 80)}`);
  }
  for (const m of src.matchAll(/\b(placeholder|title|aria-label|alt)="([^"]*)"/g)) {
    if (!LETTERS.test(m[2]) || KEEP.has(m[2])) continue;
    leftovers.push(`${rel}:${lineOf(src, m.index)}  ${m[1]}  ${m[2].slice(0, 80)}`);
  }
}

const missing = [];
for (const [text, where] of keys) {
  if (KEEP.has(text) || !LETTERS.test(text)) continue;
  const dict = VIETNAMESE.test(text) ? en : vi;
  if (!(text in dict)) missing.push(`${where}  ${VIETNAMESE.test(text) ? "en" : "vi"}  ${text}`);
}

if (leftovers.length) console.log(`Text not wrapped in t() (${leftovers.length}):\n  ${leftovers.join("\n  ")}`);
if (missing.length) console.log(`Missing translations (${missing.length}):\n  ${missing.join("\n  ")}`);
const unused = [...Object.keys(vi), ...Object.keys(en)].filter((k) => !keys.has(k));
if (unused.length) console.log(`Unused entries (${unused.length}): ${unused.slice(0, 20).join(" | ")}`);
console.log(`${keys.size} texts, ${missing.length} missing, ${leftovers.length} not wrapped.`);
process.exit(missing.length || leftovers.length ? 1 : 0);
