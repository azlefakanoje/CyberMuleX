/** Small, dependency-free scale helpers for the SVG charts. */

/** Round "nice" tick step (1, 2, 2.5, 5 × 10^k) so axes read 0 / 5 / 10, never 0 / 3.7 / 7.4. */
export function niceStep(raw: number): number {
  if (!(raw > 0) || !Number.isFinite(raw)) return 1;
  const exp = Math.floor(Math.log10(raw));
  const base = 10 ** exp;
  const f = raw / base;
  const nice = f <= 1 ? 1 : f <= 2 ? 2 : f <= 2.5 ? 2.5 : f <= 5 ? 5 : 10;
  return nice * base;
}

/** Ticks from 0 to a nice maximum covering `max` (at least one step). Integer data keeps integer ticks. */
export function niceTicks(max: number, count = 4, integer = false): number[] {
  const safe = Math.max(0, Number.isFinite(max) ? max : 0);
  let step = niceStep(safe / count || 1);
  if (integer) step = Math.max(1, Math.ceil(step));
  const top = Math.max(step, Math.ceil(safe / step) * step);
  const ticks: number[] = [];
  for (let v = 0; v <= top + step / 1e6; v += step) ticks.push(Number(v.toFixed(10)));
  return ticks;
}

/** Path for a column with a 4px rounded data end and a square baseline. */
export function columnPath(x: number, y: number, width: number, height: number, radius = 4): string {
  if (height <= 0 || width <= 0) return "";
  const r = Math.min(radius, width / 2, height);
  return `M${x},${y + height}V${y + r}Q${x},${y} ${x + r},${y}H${x + width - r}Q${x + width},${y} ${x + width},${y + r}V${y + height}Z`;
}

/** Path for a horizontal bar growing right from x, rounded at the data end only. */
export function barPath(x: number, y: number, width: number, height: number, radius = 4): string {
  if (height <= 0 || width <= 0) return "";
  const r = Math.min(radius, height / 2, width);
  return `M${x},${y}H${x + width - r}Q${x + width},${y} ${x + width},${y + r}V${y + height - r}Q${x + width},${y + height} ${x + width - r},${y + height}H${x}Z`;
}

/** Pick at most `max` evenly spaced indices (always including the first and last) for axis labels. */
export function labelIndices(length: number, max = 8): number[] {
  if (length <= max) return Array.from({ length }, (_, i) => i);
  const step = Math.ceil((length - 1) / (max - 1));
  const out: number[] = [];
  for (let i = 0; i < length; i += step) out.push(i);
  if (out[out.length - 1] !== length - 1) {
    if (length - 1 - out[out.length - 1]! < step / 2) out.pop();
    out.push(length - 1);
  }
  return out;
}

/** Minimum width of one period's hover/tap area (WCAG 2.5.8 target size). */
export const MIN_BAND = 24;

/** Drawing width: the container width, or wider when each of `count` periods would get less than MIN_BAND. */
export function contentWidth(containerWidth: number, count: number, marginX: number): number {
  return Math.max(containerWidth, marginX + count * MIN_BAND);
}
