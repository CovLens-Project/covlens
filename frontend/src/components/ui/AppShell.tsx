"use client";

import Image from "next/image";
import Link from "next/link";
import { usePathname } from "next/navigation";
import type { Role } from "@covlens/contracts";
import { createContext, useContext, useEffect, useState, type ReactNode } from "react";
import styles from "./AppShell.module.css";
import { Icon } from "./Icon";
import { labelFor } from "./labels";

// Hrefs follow the G-03..G-08 routes in 07_WORK_BREAKDOWN. `roles` omitted means both roles see the item.
// Wireframe v3 shows 검토 업무 (follow-ups, GET /follow-ups is open to all roles in 05) to everyone.
const MENU_ITEMS: readonly { href: string; key: string; roles?: readonly Role[] }[] = [
  { href: "/", key: "dashboard" },
  { href: "/projects", key: "assets" },
  { href: "/runs", key: "quarterly_run" },
  { href: "/reviews", key: "reviews" },
  { href: "/history", key: "history" },
  { href: "/reports", key: "reports" },
];

const shell = (key: string) => labelFor("shell", key);

export type Crumb = { label: string; href?: string };

// Pages deeper than a menu item (asset, run) replace the default trail (captures 04, 39:
// "CovLens / 투자자산 관리 / Viking Link"). The override lives only while the page is mounted.
const CrumbsContext = createContext<(crumbs: readonly Crumb[] | null) => void>(() => undefined);

export function useCrumbs(crumbs: readonly Crumb[] | null) {
  const set = useContext(CrumbsContext);
  const key = JSON.stringify(crumbs);
  useEffect(() => {
    set(crumbs);
    return () => set(null);
    // key captures the crumbs' content; the array identity changes every render
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [set, key]);
}

type AppShellProps = {
  children: ReactNode;
  crumbs?: readonly Crumb[];
  // Absent on screens without a signed-in user; the menu then shows only the role-free items.
  user?: { displayName: string; role: Role };
  onLogout?: () => void;
  // Count pills on menu items by key (wireframe v3: open follow-ups on 검토 업무). Zero hides the pill.
  counts?: Readonly<Partial<Record<string, { count: number; label: string }>>>;
  // Where the bell goes and how many items wait there; the caller owns the business meaning.
  alerts?: { href: string; label: string };
};

export function isActive(pathname: string, href: string): boolean {
  return href === "/" ? pathname === "/" : pathname === href || pathname.startsWith(`${href}/`);
}

export function visibleMenu(role: Role | undefined) {
  return MENU_ITEMS.filter((item) => item.roles === undefined || (role !== undefined && item.roles.includes(role)));
}

export function AppShell({ children, crumbs, user, onLogout, counts, alerts }: AppShellProps) {
  const pathname = usePathname() ?? "/";
  // Default trail is the active menu item (capture 02: "CovLens / 대시보드"); pages may override.
  const items = visibleMenu(user?.role);
  const activeItem = MENU_ITEMS.find((item) => isActive(pathname, item.href));
  const [override, setOverride] = useState<readonly Crumb[] | null>(null);
  const own = override ?? crumbs ?? (activeItem ? [{ label: labelFor("nav", activeItem.key) }] : []);
  const trail: readonly Crumb[] = [{ label: shell("brand"), href: "/" }, ...own];
  return (
    <div className={styles.shell}>
      <a className={styles.skip} href="#main">
        {shell("skip_to_content")}
      </a>
      <header className={styles.topbar}>
        <Link href="/" className={styles.brand}>
          {/* Team brand mark (D-59), white on the black bar; the brand name beside it is the label. */}
          <Image className={styles.logo} src="/logo.png" alt="" width={36} height={36} priority />
          {shell("brand")}
          <span className={styles.tagline}>{shell("tagline")}</span>
        </Link>
        <nav aria-label={shell("menu_label")} className={styles.menu}>
          {items.map((item) => {
            const active = isActive(pathname, item.href);
            const badge = counts?.[item.key]?.count ? counts[item.key] : undefined;
            return (
              <Link
                key={item.href}
                href={item.href}
                className={`${styles.menuItem} ${active ? styles.active : ""}`}
                aria-current={active ? "page" : undefined}
                aria-label={badge ? `${labelFor("nav", item.key)} · ${badge.label}` : undefined}
              >
                {labelFor("nav", item.key)}
                {badge ? (
                  <span className={styles.pill} aria-hidden="true">
                    {badge.count}
                  </span>
                ) : null}
              </Link>
            );
          })}
        </nav>
        {user ? (
          <div className={styles.user}>
            {alerts ? (
              <Link href={alerts.href} className={styles.iconButton} aria-label={alerts.label} title={alerts.label}>
                <Icon name="bell" size={24} />
              </Link>
            ) : null}
            <span className={styles.userName}>
              <Icon name="user" size={24} />
              {user.displayName} · {labelFor("role", user.role)}
            </span>
            <button type="button" className={styles.iconButton} onClick={onLogout} aria-label={labelFor("auth", "logout")} title={labelFor("auth", "logout")}>
              <Icon name="logout" size={24} />
            </button>
          </div>
        ) : null}
      </header>
      <nav aria-label={shell("crumbs_label")} className={styles.crumbs}>
        <div className={styles.crumbsInner}>
          {trail.map((c, i) => (
            <span key={`${i}-${c.label}`}>
              {i > 0 ? <span className={styles.sep} aria-hidden="true">/</span> : null}
              {c.href && i < trail.length - 1 ? (
                <Link href={c.href} className={i > 0 ? styles.crumbLink : undefined}>
                  {c.label}
                </Link>
              ) : i === trail.length - 1 && i > 1 ? (
                <strong className={styles.crumbHere}>{c.label}</strong>
              ) : (
                c.label
              )}
            </span>
          ))}
        </div>
      </nav>
      <main id="main" className={styles.main}>
        <CrumbsContext.Provider value={setOverride}>{children}</CrumbsContext.Provider>
      </main>
    </div>
  );
}
