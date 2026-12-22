import { describeDateTime, type NaiveZone } from "../../utils/format";

export interface DateTimeProps {
  value: string | null | undefined;
  withSeconds?: boolean;
  /** How to read a value without an offset (default: case data, IST). */
  naiveZone?: NaiveZone;
  /** Display zone; defaults to the viewer's local time zone. */
  timeZone?: string;
  className?: string;
}

/**
 * A backend timestamp shown in the viewer's local time with its zone, e.g. "18 Dec 2026, 03:17 IST".
 * The machine-readable instant is in dateTime and the long form in the tooltip, so the value is
 * unambiguous for every reader.
 */
export function DateTime({ value, withSeconds = false, naiveZone, timeZone, className }: DateTimeProps) {
  const d = describeDateTime(value, { withSeconds, naiveZone, timeZone });
  if (!d) return <span className={className}>{value || "—"}</span>;
  return (
    <time className={className ? `datetime ${className}` : "datetime"} dateTime={d.iso} title={d.full}>
      {d.text}
      {d.zone && <span className="datetime__zone"> {d.zone}</span>}
    </time>
  );
}
