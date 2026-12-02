// Stars a primary-school learner earns for exercises solved correctly (chat intent "homework_correct").
// Phase 1 keeps them in this browser only (per account); phase 2 moves them to the server so parents see them.
const key = (owner) => `kid_stars:${owner || "anon"}`;

export const readStars = (owner) => {
  const n = Number(localStorage.getItem(key(owner)));
  return Number.isFinite(n) && n > 0 ? Math.floor(n) : 0;
};

export const addStar = (owner) => {
  const next = readStars(owner) + 1;
  localStorage.setItem(key(owner), String(next));
  return next;
};

// Badges unlocked by the number of stars.
export const BADGES = [
  { stars: 1, emoji: "🌱", name: "Hạt mầm chăm chỉ" },
  { stars: 5, emoji: "🐣", name: "Gà con ham học" },
  { stars: 10, emoji: "🦊", name: "Cáo nhỏ thông minh" },
  { stars: 20, emoji: "🦉", name: "Cú mèo thông thái" },
  { stars: 50, emoji: "🦁", name: "Sư tử dũng cảm" },
  { stars: 100, emoji: "🚀", name: "Nhà thám hiểm tri thức" },
];

export const isPrimaryGrade = (grade) => Number.isInteger(grade) && grade >= 1 && grade <= 5;
