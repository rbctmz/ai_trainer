"use client";

import { useEffect, useRef, useState } from "react";
import { LthrSettings } from "@/components/settings/LthrSettings";
import useSWR, { useSWRConfig } from "swr";
import { fetcher, postJSON, putJSON } from "@/lib/api";
import { formatWatts, thresholdSourceLabel } from "@/lib/thresholdLabels";
import type { AthleteProfileResponse, EffectiveFtpThreshold, ThresholdContexts, ThresholdValue } from "@/lib/types";

const path = "/api/settings/thresholds/ftp";
const focus = "focus-visible:outline focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-accent dark:focus-visible:outline-ink";

function Metric({ label, item }: { label: string; item: ThresholdValue }) {
  return (
    <div>
      <dt className="text-sm text-ink-soft">{label}</dt>
      <dd className="mt-1 text-xl font-bold tabular-nums text-ink">
        {item.value == null ? "Без цели" : formatWatts(item.value)}
      </dd>
      {item.source && <dd className="mt-0.5 text-sm text-ink-soft">{thresholdSourceLabel(item.source)}</dd>}
    </div>
  );
}

function ResetPreview({ tss, planning }: ThresholdContexts) {
  const same = tss.value === planning.value && tss.source === planning.source;
  return (
    <div className="text-sm text-ink-soft">
      <h3 className="mb-1 font-semibold text-ink">После сброса</h3>
      {same ? (
        <p>Нагрузка и новые планы — {formatWatts(tss.value)} · {thresholdSourceLabel(tss.source)}</p>
      ) : (
        <>
          <p>Нагрузка — {formatWatts(tss.value)} · {thresholdSourceLabel(tss.source)}</p>
          <p>Новые планы — {planning.value == null ? "без цели по FTP" : `${formatWatts(planning.value)} · ${thresholdSourceLabel(planning.source)}`}</p>
        </>
      )}
    </div>
  );
}

export function ThresholdsSection() {
  const { mutate: mutateCache } = useSWRConfig();
  const { data, error, isLoading, mutate } = useSWR<AthleteProfileResponse>("/api/athlete-profile", fetcher);
  const [draft, setDraft] = useState("");
  const [pending, setPending] = useState<"save" | "reset" | null>(null);
  const [failure, setFailure] = useState(false);
  const [message, setMessage] = useState("");
  const lock = useRef(false);
  const heading = useRef<HTMLHeadingElement>(null);
  const ftp = data?.effective_thresholds?.ftp;
  const valid = /^\d+$/.test(draft) && Number(draft) >= 1 && Number(draft) <= 1000;
  const alreadySet = ftp?.manual_value === Number(draft);
  const busy = pending !== null;

  useEffect(() => {
    if (window.location.hash === "#thresholds") heading.current?.focus();
  }, []);

  async function change(action: "save" | "reset") {
    if (lock.current || !ftp || (action === "save" && (!valid || alreadySet))) return;
    lock.current = true;
    setPending(action);
    setFailure(false);
    setMessage("");
    try {
      const result = action === "reset"
        ? await postJSON<EffectiveFtpThreshold>(`${path}/reset`, undefined)
        : await putJSON<EffectiveFtpThreshold>(path, { value: Number(draft) });
      // Keep every reader of the profile in sync, then refresh drift warnings.
      await mutate(current => current ? {
        ...current,
        effective_thresholds: { ...current.effective_thresholds, ftp: result },
      } : current, { revalidate: false });
      setDraft("");
      setMessage(action === "reset" ? "Автоматический выбор восстановлен." : "FTP сохранён.");
      void mutate();
      void mutateCache("/api/settings/thresholds/lthr/estimates");
    } catch {
      setFailure(true);
      setMessage("Не удалось сохранить изменение. Попробуйте ещё раз.");
    } finally {
      lock.current = false;
      setPending(null);
    }
  }

  return (
    <section id="thresholds" aria-labelledby="thresholds-heading" className="scroll-mt-4 rounded-card border border-surface-border bg-surface p-4 shadow-card sm:p-5">
      <h2 id="thresholds-heading" ref={heading} tabIndex={-1} className={`w-fit text-base font-semibold text-ink ${focus}`}>
        Тренировки и пороги
      </h2>
      <p className="mt-1 text-sm text-ink-soft">FTP — пороговая мощность на велосипеде.</p>

      {/* Reserve space while loading to keep the #coverage anchor below in view. */}
      {isLoading && !data ? (
        <p role="status" className="mt-4 min-h-80 text-sm text-ink-soft sm:min-h-48">Загружаем пороги…</p>
      ) : (!data && error) || !ftp?.tss || !ftp.planning || !ftp.after_reset?.tss || !ftp.after_reset.planning ? (
        <p role="alert" className="mt-4 text-sm text-ink">
          Не удалось загрузить пороги.{" "}
          <button type="button" onClick={() => void mutate()} className={`font-medium underline ${focus}`}>Повторить</button>
        </p>
      ) : (
        <>
          <dl className="mt-4 grid grid-cols-2 gap-3 rounded-xl bg-surface-muted p-3 sm:grid-cols-3 sm:p-4">
            <Metric label="Нагрузка (TSS)" item={ftp.tss} />
            <Metric label="Новые планы" item={ftp.planning} />
            <div className="col-span-2 flex flex-wrap items-baseline justify-between gap-1 border-t border-surface-border pt-3 sm:col-span-1 sm:block sm:border-0 sm:pt-0">
              <dt className="text-sm text-ink-soft">FTP из профиля</dt>
              <dd className="font-semibold tabular-nums text-ink sm:mt-1 sm:text-xl">
                {ftp.profile_value == null ? "Нет данных" : formatWatts(ftp.profile_value)}
              </dd>
            </div>
          </dl>

          <div className="mt-4 grid gap-3 sm:grid-cols-[minmax(0,1fr)_auto] sm:items-end">
            <div>
              <label htmlFor="ftp-value" className="block text-sm font-semibold text-ink">FTP, Вт</label>
              <p id="ftp-help" className="mb-2 mt-1 text-sm text-ink-soft">Введите целое число от 1 до 1000.</p>
              <input
                id="ftp-value"
                inputMode="numeric"
                autoComplete="off"
                value={draft}
                disabled={busy}
                onChange={event => {
                  setDraft(event.target.value);
                  setMessage("");
                  setFailure(false);
                }}
                aria-invalid={draft !== "" && !valid}
                aria-describedby="ftp-help ftp-preview"
                className={`min-h-11 w-full rounded-lg border bg-surface px-3 py-2 text-base tabular-nums text-ink ${draft && !valid ? "border-tone-danger" : "border-ink-soft/60"} ${focus}`}
              />
            </div>
            <div id="ftp-preview" aria-live="polite" className="text-sm text-ink empty:hidden sm:col-span-2">
              {draft && !valid ? "Проверьте FTP. Допустимы только целые числа от 1 до 1000 Вт." :
                alreadySet ? "Это значение уже установлено вручную." :
                valid ? (
                  <div className="rounded-lg border-l-4 border-tone-warning bg-tone-warning/10 px-3 py-2">
                    <p className="font-semibold">Было {formatWatts(ftp.tss.value)} для TSS. Станет {formatWatts(Number(draft))} вручную.</p>
                    <p className="mt-1">Этот FTP будет использоваться для локального расчёта нагрузки и новых планов. Синхронизация не заменит его.</p>
                  </div>
                ) : null}
            </div>
            <button type="button" disabled={!valid || alreadySet || busy} onClick={() => change("save")}
              className={`min-h-11 rounded-lg bg-accent px-5 py-2 text-sm font-semibold text-accent-foreground disabled:cursor-not-allowed disabled:opacity-60 sm:col-start-2 sm:row-start-1 ${focus}`}>
              {pending === "save" ? "Сохраняем…" : "Сохранить FTP"}
            </button>
          </div>
          {ftp.manual_value != null && (
            <div className="mt-5 flex flex-col gap-3 border-t border-surface-border pt-4 sm:flex-row sm:items-center sm:justify-between">
              <ResetPreview {...ftp.after_reset} />
              <button type="button" disabled={busy} onClick={() => change("reset")}
                className={`min-h-11 shrink-0 rounded-lg border border-surface-border px-3 py-2 text-sm font-semibold text-ink hover:bg-surface-muted disabled:opacity-60 ${focus}`}>
                {pending === "reset" ? "Возвращаем…" : "Вернуть автоматический выбор"}
              </button>
            </div>
          )}
          {message && <p role={failure ? "alert" : "status"} className="mt-3 text-sm font-medium text-ink">{message}</p>}
        </>
      )}
      {data && <LthrSettings data={data} mutate={mutate} />}
      {error && data && (
        <div role="alert" className="mt-4 rounded-lg border border-tone-warning/50 p-3 text-sm text-ink">
          Не удалось обновить пороги. Показаны последние полученные значения.{" "}
          <button type="button" onClick={() => void mutate()} className={`font-medium underline ${focus}`}>
            Обновить пороги
          </button>
        </div>
      )}
    </section>
  );
}
