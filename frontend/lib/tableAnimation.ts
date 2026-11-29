export function cellDelayMs(rowIndex: number, colIndex: number): number {
  const safeRow = Number.isFinite(rowIndex) ? Math.max(0, Math.trunc(rowIndex)) : 0;
  const safeCol = Number.isFinite(colIndex) ? Math.max(0, Math.trunc(colIndex)) : 0;
  return (safeRow % 8) * 24 + (safeCol % 6) * 32;
}
