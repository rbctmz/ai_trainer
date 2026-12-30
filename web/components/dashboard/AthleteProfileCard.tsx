"use client";
import useSWR from "swr";
import Link from "next/link";
import { fetcher } from "@/lib/api";
import { dataSourceLabel } from "@/lib/sourceLabels";
import { AthleteProfileResponse, SportLthr } from "@/lib/types";
import { formatWatts, thresholdSourceLabel } from "@/lib/thresholdLabels";

function formatSyncedAt(value: string | null): string | null {
  if (!value) return null;
  const parsed = new Date(value);
  if (Number.isNaN(parsed.getTime())) return value;
  return parsed.toLocaleDateString("ru-RU", { day: "2-digit", month: "2-digit", year: "numeric" });
}

function formatPace(secondsPerKm: number | null | undefined): string {
  if (
    secondsPerKm == null ||
    !Number.isFinite(secondsPerKm) ||
    secondsPerKm <= 0
  ) {
    return "—";
  }
  const rounded = Math.round(secondsPerKm);
  return `${Math.floor(rounded / 60)}:${String(rounded % 60).padStart(2, "0")}/км`;
}

function formatSwimPace(secondsPer100m: number | null | undefined): string {
  if (
    secondsPer100m == null ||
    !Number.isFinite(secondsPer100m) ||
    secondsPer100m <= 0
  ) {
    return "—";
  }
  const rounded = Math.round(secondsPer100m);
  return `${Math.floor(rounded / 60)}:${String(rounded % 60).padStart(2, "0")}/100м`;
}

function formatLthr(entry: SportLthr | undefined): string {
  if (!entry) return "Нет данных";
  if (entry.status === "valid" && entry.bpm != null) return `${entry.bpm} уд/мин`;
  if (entry.status === "invalid") return "Некорректное значение";
  if (entry.status === "ambiguous") return "Неоднозначное значение";
  return "Нет данных";
}

export function AthleteProfileCard({ className = "" }: { className?: string }) {
  const { data, error, isLoading, mutate } = useSWR<AthleteProfileResponse>(
    "/api/athlete-profile",
    fetcher,
  );

  if (isLoading) {
    return (
      <div className={`rounded-card border border-surface-border bg-surface p-4 shadow-card animate-pulse h-24 ${className}`} />
    );
  }

  if (error) {
    return (
      <div role="alert" className={`rounded-card border border-tone-danger/30 bg-surface p-4 ${className}`}>
        <p className="text-sm text-tone-danger">Не удалось загрузить профиль атлета.</p>
        <button type="button" onClick={() => void mutate()} className="mt-2 text-sm text-accent underline focus-visible:outline focus-visible:outline-2">Повторить</button>
      </div>
    );
  }

  const profile = data?.profile ?? null;
  const ftp = data?.effective_thresholds?.ftp?.tss;
  const syncedAtLabel = formatSyncedAt(profile?.synced_at ?? null);
  const thresholdPaceSyncedAtLabel = formatSyncedAt(
    profile?.threshold_pace_synced_at ?? null,
  );
  const swimThresholdPaceSyncedAtLabel = formatSyncedAt(
    profile?.swim_threshold_pace_synced_at ?? null,
  );

  return (
    <div className={`rounded-card border border-surface-border bg-surface p-4 shadow-card ${className}`}>
      <div className="mb-1 text-xs font-medium uppercase tracking-wide text-ink-soft">
        Профиль атлета
      </div>

      <div className="mb-3 flex flex-wrap items-center justify-between gap-2 border-b border-surface-border py-3">
        <div>
          <div className="text-sm text-ink-soft">FTP для нагрузки</div>
          <div className="text-xl font-bold tabular-nums text-ink">{formatWatts(ftp?.value ?? null)}</div>
          {ftp && <div className="text-sm text-ink-soft">{thresholdSourceLabel(ftp.source)}</div>}
        </div>
        <Link href="/settings#thresholds"
          className="py-2 text-sm font-medium text-accent underline underline-offset-4 focus-visible:outline focus-visible:outline-2 dark:text-ink">
          Настроить пороги
        </Link>
      </div>
      {data?.effective_thresholds?.lthr_by_sport && (
        <div className="mb-3 border-b border-surface-border pb-3">
          <div className="text-xs text-ink-soft">Порог ЧСС для нагрузки (LTHR)</div>
          <dl className="mt-1 space-y-1 text-sm text-ink">
            {([ ["bike", "Велосипед"], ["run", "Бег"], ["swim", "Плавание"] ] as const).map(([sport, label]) => {
              const entry = data.effective_thresholds.lthr_by_sport[sport];
              const item = entry?.tss;
              const imported = entry?.profile_value;
              const differs = imported != null && item?.source === "manual" && imported !== item.value;
              const gap = entry?.profile_status === "invalid" || entry?.profile_status === "ambiguous";
              return (
                <div key={sport} className="flex flex-wrap justify-between gap-x-3">
                  <dt className="text-ink-soft">{label}</dt>
                  <dd className="text-right font-semibold tabular-nums">
                    {item?.value == null ? "Нет данных" : `${item.value} уд/мин · ${thresholdSourceLabel(item.source)}`}
                    {differs && <div className="text-xs font-normal text-ink-soft">Из профиля: {imported} уд/мин</div>}
                    {gap && <div className="text-xs font-normal text-ink-soft">Профиль: {entry.profile_status === "invalid" ? "Некорректное значение" : "Неоднозначное значение"}</div>}
                  </dd>
                </div>
              );
            })}
          </dl>
        </div>
      )}
      {!data?.has_data ? (
        <p className="text-sm text-ink-soft">
          Импортированный профиль пока отсутствует.
        </p>
      ) : (
        <>
          <div className="grid grid-cols-2 gap-3">
            <div>
              <div className="text-xs text-ink-soft">Вес</div>
              <div className="text-lg font-semibold text-ink">
                {profile?.weight_kg != null ? `${profile.weight_kg} кг` : "—"}
              </div>
            </div>
            <div>
              <div className="text-xs text-ink-soft">Пороговый темп</div>
              <div className="text-lg font-semibold text-ink">
                {formatPace(profile?.threshold_pace_seconds_per_km)}
              </div>
              {profile?.threshold_pace_seconds_per_km != null ? (
                <div className="mt-0.5 text-xs text-ink-soft">
                  {dataSourceLabel(profile.threshold_pace_source)}
                  {thresholdPaceSyncedAtLabel ? ` · ${thresholdPaceSyncedAtLabel}` : null}
                </div>
              ) : null}
            </div>
            <div>
              <div className="text-xs text-ink-soft">Пороговый темп плавания</div>
              <div className="text-lg font-semibold text-ink">
                {formatSwimPace(profile?.swim_threshold_pace_seconds_per_100m)}
              </div>
              {profile?.swim_threshold_pace_seconds_per_100m != null ? (
                <div className="mt-0.5 text-xs text-ink-soft">
                  {dataSourceLabel(profile.swim_threshold_pace_source)}
                  {swimThresholdPaceSyncedAtLabel ? ` · ${swimThresholdPaceSyncedAtLabel}` : null}
                </div>
              ) : null}
            </div>
          </div>
          {!data?.effective_thresholds?.lthr_by_sport && <div className="mt-3 border-t border-surface-border pt-3">
            <div className="text-xs text-ink-soft">Порог ЧСС (LTHR)</div>
            {profile?.lthr_by_sport ? (
              <dl className="mt-1 space-y-1 text-sm text-ink">
                {([ ["bike", "Велосипед"], ["run", "Бег"], ["swim", "Плавание"] ] as const).map(([sport, label]) => (
                  <div key={sport} className="flex flex-wrap justify-between gap-x-3">
                    <dt className="text-ink-soft">{label}</dt>
                    <dd className="font-semibold tabular-nums">{formatLthr(profile.lthr_by_sport?.[sport])}</dd>
                  </div>
                ))}
              </dl>
            ) : (
              <>
                <div className="text-lg font-semibold tabular-nums text-ink">
                  {profile?.lthr != null ? `${profile.lthr} уд/мин` : "—"}
                </div>
                {profile?.lthr != null && <div className="text-xs text-ink-soft">Дисциплина не указана</div>}
              </>
            )}
          </div>}
          <div className="mt-2 text-xs text-ink-soft">
            Синхронизировано: {dataSourceLabel(profile?.source)}
            {syncedAtLabel ? ` · ${syncedAtLabel}` : null}
          </div>
        </>
      )}
      {data?.warnings?.length ? (
        <div className="mt-3 space-y-2">
          {data.warnings.map((warning) => (
            <div
              key={warning.kind}
              className="rounded-md border border-tone-warning/30 bg-tone-warning/10 px-3 py-2 text-sm text-ink"
            >
              {warning.message}
            </div>
          ))}
        </div>
      ) : null}
    </div>
  );
}
