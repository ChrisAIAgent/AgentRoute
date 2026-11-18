/** ADR-016: clock time with explicit next-day suffix. */
export function hhmm(min: number | null | undefined): string {
  if (min == null) return '';
  const day = Math.floor(min / 1440);
  const value = ((min % 1440) + 1440) % 1440;
  const clock = `${String(Math.floor(value / 60)).padStart(2, '0')}:${String(value % 60).padStart(2, '0')}`;
  return day > 0 ? `${clock}+${day}` : clock;
}

export function duration(min: number): string {
  const hours = Math.floor(min / 60), minutes = min % 60;
  return hours ? `${hours} 小时${minutes ? ` ${minutes} 分钟` : ''}` : `${minutes} 分钟`;
}
