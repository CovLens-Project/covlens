import type { ReactNode } from "react";

// Line icons drawn for the shell, steppers and KPI cards (captures 02, 04, 39). Decorative only:
// every icon sits next to a text label or inside an element that carries its own aria-label.
const PATHS: Record<string, ReactNode> = {
  logo: (
    <>
      <circle cx="12" cy="12" r="9.5" />
      <circle cx="12" cy="12" r="5" />
      <path d="M12 2.5v4.5M21.5 12H17M12 21.5V17M2.5 12H7" />
    </>
  ),
  bell: (
    <>
      <path d="M6 16V11a6 6 0 0 1 12 0v5l1.5 2h-15Z" />
      <path d="M10 20.5a2 2 0 0 0 4 0" />
    </>
  ),
  user: (
    <>
      <circle cx="12" cy="12" r="9.5" />
      <circle cx="12" cy="10" r="3.2" />
      <path d="M6.2 18.6a6.5 6.5 0 0 1 11.6 0" />
    </>
  ),
  logout: (
    <>
      <path d="M10 4H5.5A1.5 1.5 0 0 0 4 5.5v13A1.5 1.5 0 0 0 5.5 20H10" />
      <path d="M15 8l4 4-4 4M19 12H9" />
    </>
  ),
  grid: (
    <>
      <rect x="4.5" y="4.5" width="6" height="6" rx="1.2" />
      <rect x="13.5" y="4.5" width="6" height="6" rx="1.2" />
      <rect x="4.5" y="13.5" width="6" height="6" rx="1.2" />
      <rect x="13.5" y="13.5" width="6" height="6" rx="1.2" />
    </>
  ),
  file: (
    <>
      <path d="M14 3.5H7.5A1.5 1.5 0 0 0 6 5v14a1.5 1.5 0 0 0 1.5 1.5h9A1.5 1.5 0 0 0 18 19V7.5Z" />
      <path d="M14 3.5v4h4M9.5 12.5h5M9.5 16h5" />
    </>
  ),
  arrows: <path d="M5 8h13m-3.5-3.5L18 8l-3.5 3.5M19 16H6m3.5-3.5L6 16l3.5 3.5" />,
  bars: <path d="M5 19.5h14M8 16v-5M12 16V7.5M16 16v-3.5" />,
  checkCircle: (
    <>
      <circle cx="12" cy="12" r="8.5" />
      <path d="M8.3 12.2l2.5 2.5 4.9-5" />
    </>
  ),
  clock: (
    <>
      <circle cx="12" cy="12" r="8.5" />
      <path d="M12 7.5V12l3 2" />
    </>
  ),
  calendar: (
    <>
      <rect x="4.5" y="5.5" width="15" height="14" rx="2" />
      <path d="M4.5 10h15M8.5 3.5v4M15.5 3.5v4M9.3 14.6l1.9 1.8 3.6-3.6" />
    </>
  ),
  table: (
    <>
      <rect x="4.5" y="5.5" width="15" height="13" rx="2" />
      <path d="M4.5 10h15M4.5 14.3h15M10 10v8.5" />
    </>
  ),
  list: <path d="M10.5 7h9M10.5 12h9M10.5 17h9M4.5 7l1.3 1.3L8 6M4.5 12.2l1.3 1.3L8 11.2M4.8 17h2.8" />,
  report: (
    <>
      <rect x="5.5" y="3.5" width="13" height="17" rx="1.8" />
      <path d="M9 8h6M9 11.5h6M9 15h3.5" />
    </>
  ),
  layers: (
    <>
      <path d="M12 4l8 4.3-8 4.3-8-4.3Z" />
      <path d="M4 12.2l8 4.3 8-4.3M4 15.9l8 4.3 8-4.3" />
    </>
  ),
  folder: <path d="M3.8 7.2A1.7 1.7 0 0 1 5.5 5.5h3.8l2 2.2h7.2a1.7 1.7 0 0 1 1.7 1.7v8.4a1.7 1.7 0 0 1-1.7 1.7h-13a1.7 1.7 0 0 1-1.7-1.7Z" />,
  upload: (
    <>
      <path d="M7.5 18.5h-1a4 4 0 0 1-.6-7.95A5.5 5.5 0 0 1 16.6 9a4.6 4.6 0 0 1 .9 9.5h-1" />
      <path d="M12 19.5v-7m-3 3 3-3 3 3" />
    </>
  ),
  search: (
    <>
      <circle cx="11" cy="11" r="6" />
      <path d="M15.5 15.5 20 20" />
    </>
  ),
  check: <path d="M6 12.5l4 4 8-8.5" />,
  alert: (
    <>
      <path d="M12 4.2 20.5 19h-17Z" />
      <path d="M12 10v4M12 16.6v.2" />
    </>
  ),
  approx: <path d="M6 10c2-2 4-2 6 0s4 2 6 0M6 15c2-2 4-2 6 0s4 2 6 0" />,
  sun: (
    <>
      <circle cx="12" cy="12" r="3.6" />
      <path d="M12 3.5v2.2M12 18.3v2.2M3.5 12h2.2M18.3 12h2.2M6 6l1.6 1.6M16.4 16.4 18 18M6 18l1.6-1.6M16.4 7.6 18 6" />
    </>
  ),
  plus: <path d="M12 5.5v13M5.5 12h13" />,
  gear: (
    <>
      <circle cx="12" cy="12" r="3" />
      <path d="M12 3.5v2.3M12 18.2v2.3M3.5 12h2.3M18.2 12h2.3M6 6l1.6 1.6M16.4 16.4 18 18M6 18l1.6-1.6M16.4 7.6 18 6" />
    </>
  ),
  pulse: <path d="M3.5 12h4l2.5-6 4 12 2.5-6h4" />,
  checkSquare: (
    <>
      <rect x="5" y="4.5" width="14" height="15" rx="2" />
      <path d="M8.8 12.2l2.2 2.2 4.4-4.6" />
    </>
  ),
};

export type IconName = keyof typeof PATHS;

export function Icon({ name, size = 20, strokeWidth = 1.7, className }: { name: IconName; size?: number; strokeWidth?: number; className?: string }) {
  return (
    <svg
      className={className}
      width={size}
      height={size}
      viewBox="0 0 24 24"
      fill="none"
      stroke="currentColor"
      strokeWidth={strokeWidth}
      strokeLinecap="round"
      strokeLinejoin="round"
      aria-hidden="true"
      focusable="false"
    >
      {PATHS[name]}
    </svg>
  );
}
