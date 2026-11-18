export function displayDistance(km: number, unit = 'km'): string {
  return `${(unit === 'mi' ? km / 1.609344 : km).toFixed(2)} ${unit}`;
}

export function displayDuration(minutes: number, unit = 'min'): string {
  return unit === 'h' ? `${(minutes / 60).toFixed(2)} 小时` : `${minutes} 分钟`;
}
