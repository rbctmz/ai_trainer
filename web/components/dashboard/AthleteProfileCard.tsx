"use client";
import useSWR from "swr";
import Link from "next/link";
import { fetcher } from "@/lib/api";
import { dataSourceLabel } from "@/lib/sourceLabels";
import { AthleteProfileResponse } from "@/lib/types";
import { thresholdSourceLabel } from "@/lib/thresholdLabels";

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

  if (error && !data) {
    return (
      <div role="alert" className={`rounded-card border border-tone-danger/30 bg-surface p-4 ${className}`}>
        <p className="text-sm text-tone-danger">Не удалось загрузить профиль атлета.</p>
        <button type="button" onClick={() => void mutate()} className="mt-2 text-sm text-accent underline focus-visible:outline focus-visible:outline-2">Повторить</button>
      </div>
    );
  }

  const profile = data?.profile ?? null;
  const ftp = data?.effective_thresholds?.ftp.tss;
  const syncedAtLabel = formatSyncedAt(profile?.synced_at ?? null);
  const thresholdPaceSyncedAtLabel = formatSyncedAt(
    profile?.threshold_pace_synced_at ?? null,
  );
  const swimThresholdPaceSyncedAtLabel = formatSyncedAt(
    profile?.swim_threshold_pace_synced_at ?? null,
  );

  return (
    <div className={`rounded-card border border-surface-border bg-surface p-4 shadow-card ${className}`}>
      <div className="mb-1 text-xs font-medium uppercase tracking-wide text-ink-faint">
        Профиль атлета
      </div>

      <div className="mb-3">
        <div className="text-sm text-ink-faint">Действующее FTP</div>
        <div className="text-lg font-semibold text-ink">{ftp?.value != null ? `${ftp.value} Вт` : "—"}</div>
        {ftp ? <div className="text-sm text-ink-soft">{thresholdSourceLabel(ftp.source)}</div> : null}
        <Link href="/settings#thresholds" className="mt-2 inline-block text-sm font-medium text-accent underline focus-visible:outline focus-visible:outline-2">Настроить пороги</Link>
      </div>
      {!data?.has_data ? (
        <p className="text-sm text-ink-soft">
          Импортированный профиль пока отсутствует.
        </p>
      ) : (
        <>
          <div className="grid grid-cols-2 gap-3 sm:grid-cols-5">
            <div>
              <div className="text-[11px] text-ink-faint">Вес</div>
              <div className="text-lg font-semibold text-ink">
                {profile?.weight_kg != null ? `${profile.weight_kg} кг` : "—"}
              </div>
            </div>
            <div>
              <div className="text-[11px] text-ink-faint">LTHR</div>
              <div className="text-lg font-semibold text-ink">
                {profile?.lthr != null ? `${Math.round(profile.lthr)} уд/мин` : "—"}
              </div>
            </div>
            <div>
              <div className="text-[11px] text-ink-faint">Пороговый темп</div>
              <div className="text-lg font-semibold text-ink">
                {formatPace(profile?.threshold_pace_seconds_per_km)}
              </div>
              {profile?.threshold_pace_seconds_per_km != null ? (
                <div className="mt-0.5 text-[10px] text-ink-faint">
                  {dataSourceLabel(profile.threshold_pace_source)}
                  {thresholdPaceSyncedAtLabel ? ` · ${thresholdPaceSyncedAtLabel}` : null}
                </div>
              ) : null}
            </div>
            <div>
              <div className="text-[11px] text-ink-faint">Пороговый темп плавания</div>
              <div className="text-lg font-semibold text-ink">
                {formatSwimPace(profile?.swim_threshold_pace_seconds_per_100m)}
              </div>
              {profile?.swim_threshold_pace_seconds_per_100m != null ? (
                <div className="mt-0.5 text-[10px] text-ink-faint">
                  {dataSourceLabel(profile.swim_threshold_pace_source)}
                  {swimThresholdPaceSyncedAtLabel ? ` · ${swimThresholdPaceSyncedAtLabel}` : null}
                </div>
              ) : null}
            </div>
          </div>
          <div className="mt-2 text-[11px] text-ink-faint">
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
                  className="rounded-md border border-tone-warning/30 bg-tone-warning/10 px-3 py-2 text-xs text-tone-warning"
                >
                  {warning.message}
                </div>
              ))}
            </div>
          ) : null}
    </div>
  );
}
