import { redirect } from "next/navigation";
import { activityDetailPath } from "@/lib/activityNavigation";
import { ActivityList } from "./ActivityList";

export default function ActivitiesPage({
  searchParams,
}: {
  searchParams: { activity_id?: string | string[] };
}) {
  const id = typeof searchParams.activity_id === "string" ? searchParams.activity_id.trim() : "";
  if (id && id !== "." && id !== "..") redirect(activityDetailPath(id));
  return <ActivityList />;
}
