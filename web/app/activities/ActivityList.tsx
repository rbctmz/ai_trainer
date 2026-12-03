"use client";

import { Fragment, useEffect, useRef, useState } from "react";
import useSWR from "swr";
import { fetcher } from "@/lib/api";
import { activityAnchor, activityListEndpoint, focusActivitySource } from "@/lib/activityNavigation";
import type { Activity, ActivitiesResponse, AthleteProfileResponse } from "@/lib/types";
import { ActivityDetailLink } from "@/components/activities/ActivityDetailLink";
import { DrillDownHeader } from "@/components/ui/DrillDownHeader";

const TSS_SOURCE_LABELS: Record<string, string> = {
  power: "по мощности",
  pace: "по темпу",
  heart_rate: "по пульсу",
  heuristic: "оценочно",
  stages: "по этапам",
};

function formatCssPace(secondsPer100m: number): string {
  const rounded = Math.round(secondsPer100m);
  return `${Math.floor(rounded / 60)}:${String(rounded % 60).padStart(2, "0")}/100м`;
}

function tssProvenanceLabel(activity: Activity): string | null {
  const sourceLabel = activity.tss_source ? TSS_SOURCE_LABELS[activity.tss_source] : null;
  if (!sourceLabel) return null;
  if (activity.tss_source === "power" && activity.tss_ftp_used != null) {
    return `${sourceLabel}, FTP ${Math.round(activity.tss_ftp_used)}`;
  }
  if (activity.tss_source === "pace" && activity.tss_pace_used != null) {
    return `${sourceLabel}, CSS ${formatCssPace(activity.tss_pace_used)}`;
  }
  return sourceLabel;
}

function ftpDriftHint(
  activity: Activity,
  profileFtp: number | null | undefined,
): string | null {
  if (
    activity.tss_source !== "power" ||
    activity.tss_ftp_used == null ||
    activity.tss_ftp_used <= 0 ||
    profileFtp == null ||
    profileFtp <= 0
  ) {
    return null;
  }
  const used = activity.tss_ftp_used;
  const base = Math.min(used, profileFtp);
  const pct = (Math.abs(profileFtp - used) / base) * 100;
  if (pct < 10) {
    return null;
  }
  return `FTP профиля сейчас ${Math.round(profileFtp)} Вт, эта активность посчитана по ${Math.round(used)} Вт`;
}

export function ActivityList() {
  // api-contract: manual: /api/activities
  const { data, error, isLoading } = useSWR<ActivitiesResponse>(
    activityListEndpoint,
    fetcher,
  );
  const { data: profileData } = useSWR<AthleteProfileResponse>(
    "/api/athlete-profile",
    fetcher,
  );
  const [returnedActivity, setReturnedActivity] = useState<string | null>(null);
  const restored = useRef(false);

  useEffect(() => {
    try {
      const anchor = decodeURIComponent(window.location.hash.slice(1));
      if (anchor.startsWith(activityAnchor(""))) {
        setReturnedActivity(anchor.slice(activityAnchor("").length));
      }
    } catch {
      // Ignore a malformed fragment.
    }
  }, []);

  useEffect(() => {
    if (!data?.has_data || !returnedActivity || restored.current) return;
    restored.current = true;
    focusActivitySource(activityAnchor(returnedActivity));
  }, [data?.has_data, returnedActivity]);

  return (
    <main className="space-y-5">
      <DrillDownHeader title="Активности" />

      {isLoading ? <div className="h-40 animate-pulse rounded-card bg-surface" /> : null}
      {error ? (
        <div className="rounded-card border border-tone-danger/30 bg-tone-danger/10 p-4 text-sm text-tone-danger">
          Не удалось загрузить активности. Проверьте, что ./run_web.sh запущен.
        </div>
      ) : null}

      {data?.has_data ? (
        <>
          <div className="grid grid-cols-2 gap-3 sm:grid-cols-4">
            <Total label="Тренировок" value={`${data.totals.count ?? data.count}`} />
            <Total label="Дистанция" value={`${data.totals.distance_km ?? 0} км`} />
            <Total label="Время" value={`${data.totals.duration_hours ?? 0} ч`} />
            <Total label="Σ TSS" value={`${data.totals.tss ?? 0}`} />
          </div>

          <div className="overflow-x-auto rounded-card border border-surface-border bg-surface shadow-card">
            <table className="w-full text-sm">
              <thead>
                <tr className="border-b border-surface-border text-left text-xs uppercase tracking-wide text-ink-faint">
                  <th className="px-4 py-2.5 font-medium">Дата</th>
                  <th className="px-4 py-2.5 font-medium">Спорт</th>
                  <th className="px-4 py-2.5 text-right font-medium">Мин</th>
                  <th className="hidden px-4 py-2.5 text-right font-medium sm:table-cell">Км</th>
                  <th className="px-4 py-2.5 text-right font-medium">TSS</th>
                </tr>
              </thead>
              <tbody>
                {data.items.map((activity) => (
                  <ActivityTableRows
                    key={activity.activity_id}
                    activity={activity}
                    profileFtp={profileData?.profile?.ftp}
                    returnedActivity={returnedActivity}
                  />
                ))}
              </tbody>
            </table>
          </div>
        </>
      ) : null}

      {data && !data.has_data ? (
        <div className="rounded-card border border-surface-border bg-surface p-6 text-center shadow-card">
          <div className="text-lg font-semibold text-ink">Нет активностей</div>
          <p className="mt-1 text-sm text-ink-soft">
            Синхронизируйте настроенный источник, чтобы увидеть тренировки.
          </p>
        </div>
      ) : null}

    </main>
  );
}

function ActivityTableRows({
  activity,
  profileFtp,
  returnedActivity,
}: {
  activity: Activity;
  profileFtp: number | null | undefined;
  returnedActivity: string | null;
}) {
  const [toggled, setToggled] = useState<boolean | null>(null);
  const hasSegments = Boolean(activity.segments?.length);
  const expanded = toggled ?? Boolean(activity.segments?.some(segment => segment.activity_id === returnedActivity));

  return (
    <Fragment>
      <tr
        className="cursor-pointer border-b border-surface-border last:border-0 hover:bg-surface-muted focus-visible:outline focus-visible:outline-2 focus-visible:-outline-offset-2 focus-visible:outline-accent"
        onClick={(event) => {
          if (!(event.target instanceof Element) || event.target.closest("a, button")) return;
          if (event.metaKey || event.ctrlKey || event.shiftKey || event.altKey || window.getSelection()?.toString()) return;
          event.currentTarget.querySelector("a")?.click();
        }}
      >
        <td className="px-4 py-2.5 text-ink-soft">{activity.date_label ?? activity.date}</td>
        <td className="px-4 py-2.5 text-ink">
          <ActivityDetailLink
            id={activityAnchor(activity.activity_id)}
            activityId={activity.activity_id}
            origin="list"
            className="font-medium underline underline-offset-2 focus-visible:outline focus-visible:outline-2 focus-visible:outline-accent"
          >
            {activity.group_label ?? activity.activity_name ?? activity.sport_label ?? activity.sport}
          </ActivityDetailLink>
          {hasSegments ? (
            <button
              type="button"
              aria-expanded={expanded}
              aria-label={`${expanded ? "Скрыть" : "Показать"} этапы: ${activity.group_label}`}
              className="mt-1 text-xs font-medium text-tone-neutral hover:underline"
              onClick={(event) => {
                event.stopPropagation();
                setToggled(!expanded);
              }}
            >
              {expanded ? "Скрыть этапы" : `Показать этапы · ${activity.segments?.length}`}
            </button>
          ) : null}
        </td>
        <td className="px-4 py-2.5 text-right tabular-nums text-ink">
          {activity.duration_minutes ?? "—"}
        </td>
        <td className="hidden px-4 py-2.5 text-right tabular-nums text-ink sm:table-cell">
          {activity.distance_km ?? "—"}
        </td>
        <td className="px-4 py-2.5 text-right tabular-nums font-medium text-ink">
          {activity.tss ?? "—"}
          {tssProvenanceLabel(activity) ? (
            <div className="text-[11px] font-normal normal-case tabular-nums text-ink-faint">
              {tssProvenanceLabel(activity)}
            </div>
          ) : null}
          {ftpDriftHint(activity, profileFtp) ? (
            <div className="text-[11px] font-normal normal-case text-tone-warning">
              {ftpDriftHint(activity, profileFtp)}
            </div>
          ) : null}
        </td>
      </tr>
      {expanded ? <MultisportSegments activity={activity} /> : null}
    </Fragment>
  );
}

function MultisportSegments({ activity }: { activity: Activity }) {
  if (!activity.segments?.length) return null;

  return (
    <tr className="border-b border-surface-border bg-surface-muted/50">
      <td colSpan={5} className="px-4 py-3">
        <div className="text-xs font-semibold uppercase tracking-wide text-ink-faint">
          Этапы триатлона
        </div>
        <div className="mt-2 grid gap-2 sm:grid-cols-2">
          {activity.segments.map((segment, index) => (
            <ActivityDetailLink
              id={activityAnchor(segment.activity_id)}
              activityId={segment.activity_id}
              origin="list"
              key={segment.activity_id}
              aria-label={`Открыть этап: ${segment.sport_label ?? segment.sport}`}
              className="rounded-lg border border-surface-border bg-surface px-3 py-2 text-left transition hover:border-accent/50 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent"
            >
              <div className="text-xs font-medium text-ink">
                {index + 1}. {segment.sport_label ?? segment.sport}
              </div>
              <div className="mt-1 flex flex-wrap gap-x-3 gap-y-1 text-xs tabular-nums text-ink-soft">
                <span>{segment.duration_minutes ?? "—"} мин</span>
                <span>{segment.distance_km ?? "—"} км</span>
                <span>{segment.tss ?? "—"} TSS</span>
              </div>
            </ActivityDetailLink>
          ))}
        </div>
      </td>
    </tr>
  );
}

function Total({ label, value }: { label: string; value: string }) {
  return (
    <div className="rounded-card border border-surface-border bg-surface p-4 shadow-card">
      <div className="text-xs font-medium uppercase tracking-wide text-ink-faint">
        {label}
      </div>
      <div className="mt-1 text-xl font-bold text-ink">{value}</div>
    </div>
  );
}
