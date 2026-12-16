"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";
import type { ReactNode } from "react";
import styles from "./AppShell.module.css";
import { MENU_ITEMS, SHELL_LABELS } from "./shell-labels.ko";

export type Crumb = { label: string; href?: string };

type AppShellProps = {
  children: ReactNode;
  crumbs?: readonly Crumb[];
};

export function isActive(pathname: string, href: string): boolean {
  return href === "/" ? pathname === "/" : pathname === href || pathname.startsWith(`${href}/`);
}

export function AppShell({ children, crumbs }: AppShellProps) {
  const pathname = usePathname() ?? "/";
  // Default trail is the active menu item (capture 02: "CovLens / 대시보드"); pages may override.
  const activeItem = MENU_ITEMS.find((item) => isActive(pathname, item.href));
  const own = crumbs ?? (activeItem ? [{ label: activeItem.label }] : []);
  const trail: readonly Crumb[] = [{ label: SHELL_LABELS.brand, href: "/" }, ...own];
  return (
    <div className={styles.shell}>
      <a className={styles.skip} href="#main">
        {SHELL_LABELS.skipToContent}
      </a>
      <header className={styles.topbar}>
        <Link href="/" className={styles.brand}>
          {SHELL_LABELS.brand}
        </Link>
        <span className={styles.tagline}>{SHELL_LABELS.tagline}</span>
        <nav aria-label={SHELL_LABELS.menuLabel} className={styles.menu}>
          {MENU_ITEMS.map((item) => {
            const active = isActive(pathname, item.href);
            return (
              <Link
                key={item.href}
                href={item.href}
                className={`${styles.menuItem} ${active ? styles.active : ""}`}
                aria-current={active ? "page" : undefined}
              >
                {item.label}
              </Link>
            );
          })}
        </nav>
      </header>
      <nav aria-label={SHELL_LABELS.crumbsLabel} className={styles.crumbs}>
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
