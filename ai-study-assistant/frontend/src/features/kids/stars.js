// Stars are counted on the server (the learning service, +1 for each exercise solved correctly) so parents see them too.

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
