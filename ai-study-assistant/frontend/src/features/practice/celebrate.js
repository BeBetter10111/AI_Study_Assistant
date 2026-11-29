import confetti from "canvas-confetti";

const reducedMotion = () => window.matchMedia?.("(prefers-reduced-motion: reduce)").matches;

// A short burst for an accepted submission; a bigger one when a streak milestone or badge is reached.
export function celebrate(big = false) {
  if (reducedMotion()) return;
  const colors = ["#c6613f", "#e3bb62", "#7ccf9a", "#5b8def"];
  confetti({ particleCount: big ? 160 : 90, spread: big ? 100 : 70, origin: { y: 0.7 }, colors, disableForReducedMotion: true });
  if (big) {
    setTimeout(() => confetti({ particleCount: 80, angle: 60, spread: 60, origin: { x: 0, y: 0.8 }, colors }), 200);
    setTimeout(() => confetti({ particleCount: 80, angle: 120, spread: 60, origin: { x: 1, y: 0.8 }, colors }), 350);
  }
}
