/** Small line icons (decorative; always paired with visible text). */
export type IconName =
  | "pulse"
  | "shield"
  | "user"
  | "clock"
  | "lock"
  | "server"
  | "grid"
  | "folder"
  | "alert"
  | "users"
  | "network"
  | "transfer"
  | "rupee"
  | "gauge"
  | "layers"
  | "list"
  | "refresh";

const PATHS: Record<IconName, string> = {
  pulse: "M3 12h4l2.5-6 4 12 2.5-6H21",
  shield: "M12 3 4.5 6v5.5c0 4.6 3.2 8.3 7.5 9.5 4.3-1.2 7.5-4.9 7.5-9.5V6L12 3Z",
  user: "M12 12a4 4 0 1 0 0-8 4 4 0 0 0 0 8Zm-7.5 8.5c.8-3.6 3.8-5.5 7.5-5.5s6.7 1.9 7.5 5.5",
  clock: "M12 21a9 9 0 1 0 0-18 9 9 0 0 0 0 18Zm0-13.5V12l3 2",
  lock: "M6.5 10.5h11v9.5h-11zM8.5 10.5V8a3.5 3.5 0 0 1 7 0v2.5",
  server: "M4.5 4.5h15v6h-15zM4.5 13.5h15v6h-15zM8 7.5h.01M8 16.5h.01",
  grid: "M4 4h7v7H4zM13 4h7v7h-7zM4 13h7v7H4zM13 13h7v7h-7z",
  folder: "M3.5 6.5a1.5 1.5 0 0 1 1.5-1.5h4l2 2.5h8a1.5 1.5 0 0 1 1.5 1.5v8.5A1.5 1.5 0 0 1 19 19H5a1.5 1.5 0 0 1-1.5-1.5z",
  alert: "M12 3 2.5 20h19L12 3ZM12 10v4.5M12 17.2v.3",
  users: "M9 11a3.5 3.5 0 1 0 0-7 3.5 3.5 0 0 0 0 7Zm-6 9c.6-3 3-4.8 6-4.8s5.4 1.8 6 4.8M16 4.3a3.5 3.5 0 0 1 0 6.4M18 15.4c1.5.6 2.6 2.1 3 4.6",
  network: "M12 5.5a2 2 0 1 0 0-.01M5 18.5a2 2 0 1 0 0-.01M19 18.5a2 2 0 1 0 0-.01M11 7.2 6 16.8M13 7.2l5 9.6M7 18.5h10",
  transfer: "M4 8h14l-3.5-3.5M20 16H6l3.5 3.5",
  rupee: "M7 4.5h10M7 9h10M7 4.5h3.5a4.5 4.5 0 0 1 0 9H7l7.5 6.5",
  gauge: "M4 17a8 8 0 1 1 16 0M12 17l4-5",
  layers: "M12 4 3 9l9 5 9-5-9-5ZM3 14l9 5 9-5",
  list: "M8 6.5h12M8 12h12M8 17.5h12M4 6.5h.01M4 12h.01M4 17.5h.01",
  refresh: "M19.5 12a7.5 7.5 0 1 1-2.2-5.3M19.5 4.5v4h-4",
};

export function Icon({ name, size = 16 }: { name: IconName; size?: number }) {
  return (
    <svg
      className="icon"
      width={size}
      height={size}
      viewBox="0 0 24 24"
      fill="none"
      stroke="currentColor"
      strokeWidth="1.6"
      strokeLinecap="round"
      strokeLinejoin="round"
      aria-hidden="true"
      focusable="false"
    >
      <path d={PATHS[name]} />
    </svg>
  );
}
