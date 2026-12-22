import type { ReactNode } from "react";

export interface DataTableViewProps {
  caption: string;
  columns: Array<{ header: string; numeric?: boolean }>;
  rows: Array<{ key: string; cells: ReactNode[] }>;
}

/** The table twin of a chart: every plotted value, reachable without hovering. */
export function DataTableView({ caption, columns, rows }: DataTableViewProps) {
  return (
    <details className="chart-data disclosure disclosure--inline">
      <summary>Show data table</summary>
      <div className="chart-data__wrap">
        <table className="chart-data__table">
          <caption className="visually-hidden">{caption}</caption>
          <thead>
            <tr>
              {columns.map((c) => (
                <th key={c.header} scope="col" className={c.numeric ? "num" : undefined}>
                  {c.header}
                </th>
              ))}
            </tr>
          </thead>
          <tbody>
            {rows.map((r) => (
              <tr key={r.key}>
                {r.cells.map((cell, i) => (
                  <td key={i} className={columns[i]?.numeric ? "num" : undefined}>
                    {cell}
                  </td>
                ))}
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </details>
  );
}
