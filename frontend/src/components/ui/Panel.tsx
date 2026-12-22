import { useId, type CSSProperties, type ReactNode } from "react";

export interface PanelProps {
  title: string;
  /** Optional decorative icon shown before the title. */
  icon?: ReactNode;
  /** Controls rendered on the right of the header (e.g. a refresh button). */
  actions?: ReactNode;
  /** Muted footnote rendered at the bottom of the body. */
  note?: ReactNode;
  /** Position in a group of cards; staggers the entrance animation (0 = first). */
  index?: number;
  className?: string;
  children?: ReactNode;
}

type StaggerStyle = CSSProperties & { "--stagger": number };

/** Glass card used for every content block in the console. The title labels the section for screen readers. */
export function Panel({ title, icon, actions, note, index = 0, className, children }: PanelProps) {
  const headingId = useId();
  const style: StaggerStyle = { "--stagger": Math.max(0, Math.floor(index)) };
  return (
    <section className={className ? `panel ${className}` : "panel"} aria-labelledby={headingId} style={style}>
      <div className="panel__header">
        <h2 className="panel__title" id={headingId}>
          {icon && (
            <span className="panel__icon" aria-hidden="true">
              {icon}
            </span>
          )}
          {title}
        </h2>
        {actions && <div className="panel__actions">{actions}</div>}
      </div>
      <div className="panel__body">
        {children}
        {note && <p className="panel__note">{note}</p>}
      </div>
    </section>
  );
}
