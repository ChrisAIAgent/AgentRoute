/** Format service-provided minutes without wrapping overnight hours. */
export function hhmm(min: number | null | undefined): string {
  if (min == null) return '';
  return `${String(Math.floor(min / 60)).padStart(2, '0')}:${String(min % 60).padStart(2, '0')}`;
}

export function duration(min: number): string {
  const hours = Math.floor(min / 60), minutes = min % 60;
  return hours ? `${hours} 小时${minutes ? ` ${minutes} 分钟` : ''}` : `${minutes} 分钟`;
}
