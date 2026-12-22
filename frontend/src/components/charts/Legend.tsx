export interface LegendItem {
  key: string;
  name: string;
  color: string;
}

/** Series legend; the key mirrors the mark (rect for bars/columns, line for lines). */
export function Legend({ items, mark }: { items: LegendItem[]; mark: "rect" | "line" }) {
  return (
    <ul className="chart-legend" aria-label="Legend">
      {items.map((i) => (
        <li key={i.key} className="chart-legend__item">
          <span className={`chart-legend__key chart-legend__key--${mark}`} style={{ background: i.color }} aria-hidden="true" />
          {i.name}
        </li>
      ))}
    </ul>
  );
}
