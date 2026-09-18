export const planPalette = [
  "#d65a3a",
  "#395f6b",
  "#d5a33f",
  "#75826a",
  "#835f46",
  "#6f7692",
  "#a56b7a",
  "#4f806d",
] as const;

export function planColor(index: number) {
  return planPalette[index % planPalette.length];
}
