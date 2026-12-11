export type ActivityOrigin = "list" | "today" | { day: string };
export const activityListEndpoint = "/api/activities?days=30";

export function activityDetailPath(id: string) {
  return `/activities/${encodeURIComponent(id)}`;
}

export function activityAnchor(id: string) {
  return `activity-${id}`;
}

export function planningDayAnchor(day: string) {
  return `plan-day-${day}`;
}

export function parseActivityOrigin(from: unknown, day: unknown): ActivityOrigin | undefined {
  if (typeof day === "string" && /^\d{4}-\d{2}-\d{2}$/.test(day)) return { day };
  return from === "list" || from === "today" ? from : undefined;
}

export function activityReturnPath(id: string, origin?: ActivityOrigin) {
  if (origin === "today") return "/today";
  if (origin === "list") return `/activities#${encodeURIComponent(activityAnchor(id))}`;
  if (origin) return `/planning?tab=weeks&day=${origin.day}#${planningDayAnchor(origin.day)}`;
  return "/activities";
}

export function activityDetailHref(id: string, origin: ActivityOrigin) {
  const params = new URLSearchParams(typeof origin === "string" ? { from: origin } : { day: origin.day });
  return `${activityDetailPath(id)}?${params}`;
}

export function focusActivitySource(anchor: string) {
  const element = document.getElementById(anchor);
  element?.focus({ preventScroll: true });
  element?.scrollIntoView({ block: "center" });
}
