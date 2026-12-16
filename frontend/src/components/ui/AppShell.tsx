"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";
import type { Role } from "@covlens/contracts";
import { createContext, useContext, useEffect, useState, type ReactNode } from "react";
import styles from "./AppShell.module.css";
import { Icon } from "./Icon";
import { labelFor } from "./labels";
import { MockBanner } from "./MockBanner";

// Hrefs follow the G-03..G-08 routes in 07_WORK_BREAKDOWN. `roles` omitted means both roles see the item;
// 05 §1: a reviewer holds every operator permission, so only the review queue is role-limited.
const MENU_ITEMS: readonly { href: string; key: string; roles?: readonly Role[] }[] = [
  { href: "/", key: "dashboard" },
  { href: "/projects", key: "assets" },
  { href: "/runs/new", key: "quarterly_run" },
  { href: "/reviews", key: "reviews", roles: ["reviewer"] },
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
};

export function isActive(pathname: string, href: string): boolean {
  return href === "/" ? pathname === "/" : pathname === href || pathname.startsWith(`${href}/`);
}

export function visibleMenu(role: Role | undefined) {
  return MENU_ITEMS.filter((item) => item.roles === undefined || (role !== undefined && item.roles.includes(role)));
}

export function AppShell({ children, crumbs, user, onLogout }: AppShellProps) {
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
      <MockBanner />
      <header className={styles.topbar}>
        <Link href="/" className={styles.brand}>
          <Icon name="logo" size={30} strokeWidth={1.6} />
          {shell("brand")}
        </Link>
        <span className={styles.tagline}>{shell("tagline")}</span>
        <nav aria-label={shell("menu_label")} className={styles.menu}>
          {items.map((item) => {
            const active = isActive(pathname, item.href);
            return (
              <Link
                key={item.href}
                href={item.href}
                className={`${styles.menuItem} ${active ? styles.active : ""}`}
                aria-current={active ? "page" : undefined}
              >
                {labelFor("nav", item.key)}
              </Link>
            );
          })}
        </nav>
        {user ? (
          <div className={styles.user}>
            <span className={styles.userName}>
              <Icon name="user" size={22} />
              {user.displayName} · {labelFor("role", user.role)}
            </span>
            <button type="button" className={styles.iconButton} onClick={onLogout} aria-label={labelFor("auth", "logout")} title={labelFor("auth", "logout")}>
              <Icon name="logout" size={22} />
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
