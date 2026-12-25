/** Fuzzy filter for the command palette (pure; tested in fuzzy.test.ts). */

/**
 * Score `text` against `query`: null when the query's characters do not appear in order. Higher is better.
 * Rewards contiguous runs, word starts and an early first match.
 */
export function fuzzyScore(query: string, text: string): number | null {
  const q = query.trim().toLowerCase();
  if (!q) return 0;
  const t = text.toLowerCase();
  const direct = t.indexOf(q);
  if (direct >= 0) return 1000 - direct + (direct === 0 || /[\s/_:.\-@]/.test(t[direct - 1]) ? 200 : 0);
  let score = 0;
  let ti = 0;
  let run = 0;
  let first = -1;
  for (let qi = 0; qi < q.length; qi++) {
    const c = q[qi];
    if (c === " ") continue;
    const found = t.indexOf(c, ti);
    if (found < 0) return null;
    if (first < 0) first = found;
    if (found === ti && qi > 0) run++;
    else run = 0;
    const wordStart = found === 0 || /[\s/_:.\-@]/.test(t[found - 1]);
    score += 10 + run * 8 + (wordStart ? 12 : 0);
    ti = found + 1;
  }
  return score - first;
}

export function fuzzyFilter<T>(items: T[], query: string, text: (x: T) => string, limit = 200): T[] {
  if (!query.trim()) return items.slice(0, limit);
  const scored: { item: T; s: number; i: number }[] = [];
  items.forEach((item, i) => {
    const s = fuzzyScore(query, text(item));
    if (s !== null) scored.push({ item, s, i });
  });
  scored.sort((a, b) => b.s - a.s || a.i - b.i);
  return scored.slice(0, limit).map((x) => x.item);
}
