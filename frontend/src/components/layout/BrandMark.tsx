import { useId } from "react";

export function BrandMark({ size = 28 }: { size?: number }) {
  const gradientId = useId();
  return (
    <svg width={size} height={size} viewBox="0 0 32 32" aria-hidden="true" focusable="false" className="brand-mark">
      <defs>
        <linearGradient id={gradientId} x1="6" y1="6" x2="26" y2="26" gradientUnits="userSpaceOnUse">
          <stop offset="0" style={{ stopColor: "var(--palette-mist)" }} />
          <stop offset="0.6" style={{ stopColor: "var(--palette-lavender)" }} />
          <stop offset="1" style={{ stopColor: "var(--palette-dusk)" }} />
        </linearGradient>
      </defs>
      <rect x="0.5" y="0.5" width="31" height="31" rx="9" className="brand-mark__bg" />
      <path d="M8 22 L16 8 L24 22" fill="none" stroke={`url(#${gradientId})`} strokeWidth="2.2" strokeLinejoin="round" strokeLinecap="round" />
      <circle cx="16" cy="19" r="2.3" fill={`url(#${gradientId})`} />
    </svg>
  );
}
