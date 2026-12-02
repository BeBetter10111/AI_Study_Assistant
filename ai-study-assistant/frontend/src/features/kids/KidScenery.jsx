// Decorative cartoon backdrop for the child screens: drifting clouds, twinkling stars and a sun.
// Purely visual (aria-hidden, pointer-events off); animations stop under prefers-reduced-motion.
export default function KidScenery() {
  return (
    <div className="kid-scenery" aria-hidden="true">
      <span className="kid-sun" />
      <span className="kid-cloud kid-cloud--1" />
      <span className="kid-cloud kid-cloud--2" />
      <span className="kid-cloud kid-cloud--3" />
      <span className="kid-spark kid-spark--1">✦</span>
      <span className="kid-spark kid-spark--2">★</span>
      <span className="kid-spark kid-spark--3">✦</span>
      <span className="kid-spark kid-spark--4">●</span>
      <span className="kid-hills" />
    </div>
  );
}

// The study buddy: a round owl that bobs gently. Used on the home screen and next to the AI's answers.
export function KidMascot({ size = "md", mood = "happy" }) {
  return (
    <span className={`kid-mascot kid-mascot--${size} kid-mascot--${mood}`} aria-hidden="true">
      🦉
    </span>
  );
}
