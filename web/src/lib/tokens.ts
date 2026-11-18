const cache = new Map<string, number>();

/** Sizes live in tokens.css; components read the same value so CSS and layout math cannot drift. */
export function cssPx(name: string, fallback: number): number {
  const cached = cache.get(name);
  if (cached != null) return cached;
  const raw = typeof document === 'undefined' ? '' : getComputedStyle(document.documentElement).getPropertyValue(name).trim();
  const parsed = Number.parseFloat(raw);
  const value = Number.isFinite(parsed) && parsed > 0 ? parsed : fallback;
  cache.set(name, value);
  return value;
}