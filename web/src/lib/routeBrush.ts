export type BrushPoint = {x: number; y: number};
export type BrushStop = BrushPoint & {id: number; radius: number};

export interface BrushMapPreview {
  rows: readonly {id: number; position: number; transferred: boolean}[];
  removed: readonly {id: number}[];
}

/** Order contacts by the first entry into each marker's hit area. */
export function brushHits(line: BrushPoint[], stops: BrushStop[]): number[] {
  const remaining = new Map(stops.map(stop => [stop.id, stop]));
  const ordered: number[] = [];
  for (let i = 1; i < line.length; i++) {
    const start = line[i - 1], end = line[i];
    const dx = end.x - start.x, dy = end.y - start.y;
    const length = Math.hypot(dx, dy);
    if (!length) continue;
    const contacts = [];
    for (const stop of remaining.values()) {
      const x = stop.x - start.x, y = stop.y - start.y;
      const along = (x * dx + y * dy) / length;
      const offset = Math.abs(x * dy - y * dx) / length;
      if (offset > stop.radius) continue;
      const reach = Math.sqrt(stop.radius ** 2 - offset ** 2);
      if (along + reach < 0 || along - reach > length) continue;
      contacts.push({id: stop.id, entry: Math.max(0, along - reach), offset});
    }
    contacts.sort((a, b) => a.entry - b.entry || a.offset - b.offset || a.id - b.id);
    for (const {id} of contacts) {
      ordered.push(id);
      remaining.delete(id);
    }
  }
  return ordered;
}
