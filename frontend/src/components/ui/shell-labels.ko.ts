// Shell chrome text. labels.ko.json has no menu/brand group yet, so it lives here
// until the contracts package gets one (reported in G-01 handoff).
export const SHELL_LABELS = {
  brand: "CovLens",
  tagline: "계약·약정 모니터링 AI Agent",
  crumbsLabel: "경로",
  menuLabel: "주 메뉴",
  skipToContent: "본문으로 건너뛰기",
} as const;

export const MENU_ITEMS = [
  { href: "/", label: "대시보드" },
  { href: "/assets", label: "투자자산 관리" },
  { href: "/runs/new", label: "분기별 점검" },
  { href: "/reviews", label: "검토 업무" },
  { href: "/history", label: "분석 이력" },
  { href: "/reports", label: "보고서" },
] as const;
