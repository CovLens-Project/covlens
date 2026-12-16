"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";
import type { Role } from "@covlens/contracts";
import type { ReactNode } from "react";
import { Button } from "./Button";
import styles from "./AppShell.module.css";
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
  const own = crumbs ?? (activeItem ? [{ label: labelFor("nav", activeItem.key) }] : []);
  const trail: readonly Crumb[] = [{ label: shell("brand"), href: "/" }, ...own];
  return (
    <div className={styles.shell}>
      <a className={styles.skip} href="#main">
        {shell("skip_to_content")}
      </a>
      <MockBanner />
      <header className={styles.topbar}>
        <Link href="/" className={styles.brand}>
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
              {user.displayName} · {labelFor("role", user.role)}
            </span>
            <Button size="sm" onClick={onLogout}>
              {labelFor("auth", "logout")}
            </Button>
          </div>
        ) : null}
      </header>
      <nav aria-label={shell("crumbs_label")} className={styles.crumbs}>
        <div className={styles.crumbsInner}>
          {trail.map((c, i) => (
            <span key={`${i}-${c.label}`}>
              {i > 0 ? <span className={styles.sep} aria-hidden="true">/</span> : null}
              {c.href && i < trail.length - 1 ? <Link href={c.href}>{c.label}</Link> : c.label}
            </span>
          ))}
        </div>
      </nav>
      <main id="main" className={styles.main}>
        {children}
      </main>
    </div>
  );
}
