"use client";

import { useEffect, useState } from "react";
import useSWR from "swr";
import { fetcher, isDemo } from "@/lib/api";
import type { SyncProvidersResponse } from "@/lib/types";

/**
 * Read-only provider configuration (#874): labels, configured flags and the
 * recommended source. "Configured" describes installation configuration and
 * never proves reachability; secrets, ids and connection details from the
 * payload are intentionally not rendered (ASR-SEC-1). In demo mode the
 * installation-scoped request is skipped and the limitation is explained.
 */
export function ConnectionsSection() {
  // localStorage is client-only: reading it during render mismatches the
  // server HTML in demo mode (hydration error). Start unknown, resolve after
  // mount; neither branch renders differently between server and client.
  const [demo, setDemo] = useState<boolean | null>(null);
  useEffect(() => {
    setDemo(isDemo());
  }, []);
  const { data, error } = useSWR<SyncProvidersResponse>(
    demo === false ? "/api/sync/providers" : null,
    fetcher,
  );
  // #873-P2: an incomplete payload (no providers array) is an unknown state,
  // never a page crash and never a fabricated "not configured".
  const providers = data && Array.isArray(data?.providers) ? data.providers : null;

  return (
    <section aria-labelledby="settings-connections-heading" className="mt-5">
      <h2 id="settings-connections-heading" className="text-base font-semibold text-ink">
        Подключения и синхронизация
      </h2>
      <p className="mt-1 text-sm text-ink-soft">
        Откуда поступают тренировки и восстановление. Синхронизация запускается на экранах «Сегодня» и «Обзор».
      </p>
      {/* Reserve the cards' height while providers load (#873-1): expanding
          content above an anchored section must not shift its heading. */}
      <div className="mt-3 min-h-[7.5rem]">
        {demo === true ? (
          <p role="status" className="rounded-xl border border-surface-border bg-surface p-3 text-sm text-ink-soft">
            Демо-режим: конфигурация подключений относится к установке, и в демо-режиме запрос не выполняется — показаны только тестовые данные.
          </p>
        ) : error || (data && providers === null) ? (
          <p role="alert" className="rounded-xl border border-surface-border bg-surface p-3 text-sm text-tone-warning">
            Не удалось проверить настройки источников. Проверьте конфигурацию в локальном .env.
          </p>
        ) : !data || providers === null ? (
          <p role="status" className="text-sm text-ink-faint">
            Проверяем подключения…
          </p>
        ) : (
          <div className="grid gap-3 sm:grid-cols-2">
          {providers.map((provider) => (
            <article
              key={provider.source}
              className="rounded-card border border-surface-border bg-surface p-4 shadow-card"
            >
              <h3 className="text-sm font-semibold text-ink">{provider.label || provider.source}</h3>
              <p className="mt-1 flex flex-wrap items-center gap-2 text-xs">
                <span className={provider.configured === true ? "text-tone-success" : "text-ink-faint"}>
                  {provider.configured === true
                    ? "Настроен"
                    : provider.configured === false
                      ? "Не настроен"
                      : "Состояние неизвестно"}
                </span>
                {provider.source === data.recommended_source ? (
                  <span className="rounded-full border border-surface-border px-2 py-0.5 text-ink-soft">
                    Рекомендуемый источник
                  </span>
                ) : null}
              </p>
              {provider.description ? (
                <p className="mt-2 text-xs text-ink-soft">{provider.description}</p>
              ) : null}
            </article>
          ))}
          </div>
        )}
      </div>
    </section>
  );
}
