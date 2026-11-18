export interface Leg {
  id: number;
  left: number;
  length: number;
  text: string;
}

/** Approximate width of a 10px mileage label, used only to keep labels from colliding. */
export function labelWidth(text: string): number {
  return text.length * 5.4 + 6;
}

/** M6-05: widest legs win the space, every kept label stays centred on its own leg.
 *  Returns leg id -> label centre in track pixels. */
export function placeLabels(legs: Leg[], trackWidth: number): Map<number, number> {
  const placed: {id: number; center: number; half: number}[] = [];
  for (const leg of [...legs].sort((a, b) => b.length - a.length)) {
    const half = labelWidth(leg.text) / 2;
    const center = leg.left + leg.length / 2;
    if (center - half < 0 || center + half > trackWidth) continue;
    if (placed.some(p => Math.abs(p.center - center) < p.half + half + 2)) continue;
    placed.push({id: leg.id, center, half});
  }
  return new Map(placed.map(p => [p.id, p.center]));
}