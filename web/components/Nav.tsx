"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";
import { useEffect, useState } from "react";
import { isDemo, setDemo } from "@/lib/api";
import { ThemeToggle } from "@/components/ui/ThemeToggle";
import { showDevTools } from "@/lib/flags";

// 4 primary destinations only. Secondary surfaces are reachable elsewhere:
// HRV / Сон / Активности as detail sections inside «Обзор» (dashboard);
// «План vs факт» folded into «План» (#255); «Решения»/«Восстановление» are
// research/shadow surfaces gated behind a dev flag (#254). Keeping the top nav
// to 4 items removes the sideways-scrolling overflow that clipped the bar.
const links = [
  { href: "/today", label: "Сегодня" },
  { href: "/dashboard", label: "Обзор" },
  { href: "/planning", label: "План" },
  { href: "/coach", label: "Коуч" },
];

// Detail routes of «Обзор» (M1 #265): they keep the dashboard tab active.
const DASHBOARD_CHILD_ROUTES = ["/activities", "/sleep", "/hrv"];

export function Nav() {
  const pathname = usePathname();
  const [demo, setDemoState] = useState(false);
  useEffect(() => setDemoState(isDemo()), []);

  function toggleDemo() {
    setDemo(!demo);
    window.location.reload();
  }

  return (
    <div className="mb-6 space-y-2">
      {/* #873 (prototype): below 720px the bar wraps to two rows — utilities
          (gear/demo/theme) stay on the first row, primary links take the
          full second row. Single-row horizontal scrolling is gone. */}
      <nav className="flex flex-wrap items-center gap-1 rounded-card border border-surface-border bg-surface p-1 shadow-card">
        <span className="hidden px-3 text-sm font-bold text-ink sm:inline">🏃 AI Trainer</span>
        <div className="flex items-center gap-1 max-[720px]:order-3 max-[720px]:basis-full max-[720px]:gap-0.5">
          {links.map((l) => {
            const isDashboardChild =
              l.href === "/dashboard" &&
              DASHBOARD_CHILD_ROUTES.some(
                (route) => pathname === route || pathname.startsWith(route + "/"),
              );
            const active =
              pathname === l.href ||
              pathname.startsWith(l.href + "/") ||
              isDashboardChild;
            return (
              <Link
                key={l.href}
                href={l.href}
                className={`whitespace-nowrap rounded-lg px-2 py-1.5 text-sm font-medium transition sm:px-3 max-[720px]:flex-1 max-[720px]:px-1 max-[720px]:text-center max-[348px]:px-0.5 max-[348px]:text-[13px] ${
                  active ? "bg-accent text-accent-foreground" : "text-ink-soft hover:bg-surface-muted"
                }`}
              >
                {l.label}
              </Link>
            );
          })}
        </div>
        <div className="ml-auto flex items-center gap-1 max-[720px]:order-2">
          <Link
            href="/settings"
            aria-label="Настройки"
            title="Настройки"
            className={`whitespace-nowrap rounded-lg border px-2.5 py-1.5 text-sm transition ${
              pathname.startsWith("/settings")
                ? "border-accent bg-accent text-accent-foreground"
                : "border-surface-border text-ink-faint hover:bg-surface-muted"
            }`}
          >
            <span aria-hidden="true">⚙️</span>
          </Link>
          <button
            type="button"
            onClick={toggleDemo}
            title="Демо-режим: изолированные тестовые данные"
            className={`whitespace-nowrap rounded-lg border px-2 py-1.5 text-xs font-medium transition sm:px-2.5 ${
              demo
                ? "border-tone-warning bg-tone-warning/10 text-tone-warning"
                : "border-surface-border text-ink-faint hover:bg-surface-muted"
            }`}
          >
            {demo ? "● Демо" : "Демо"}
          </button>
          <ThemeToggle />
        </div>
      </nav>
      {showDevTools ? (
        <div className="flex flex-wrap items-center gap-1.5 rounded-lg border border-dashed border-tone-warning/40 bg-tone-warning/5 px-2 py-1.5">
          <span className="text-[11px] font-semibold uppercase tracking-wide text-tone-warning">
            ⚙ Dev-режим
          </span>
          <Link
            href="/decisions"
            className="rounded px-1.5 py-0.5 text-xs text-ink-soft transition hover:bg-surface-muted"
          >
            Решения
          </Link>
          <Link
            href="/recovery"
            className="rounded px-1.5 py-0.5 text-xs text-ink-soft transition hover:bg-surface-muted"
          >
            Восстановление
          </Link>
          <Link
            href="/showcase"
            className="rounded px-1.5 py-0.5 text-xs text-ink-soft transition hover:bg-surface-muted"
          >
            Компоненты
          </Link>
        </div>
      ) : null}
      {demo ? (
        <div className="rounded-lg bg-tone-warning/10 px-3 py-1.5 text-xs text-tone-warning">
          Демо-режим: показаны тестовые данные из изолированной базы. Реальные данные не затронуты.
        </div>
      ) : null}
    </div>
  );
}
