import { parseActivityOrigin } from "@/lib/activityNavigation";
import { ActivityDetail } from "./ActivityDetail";

export default function ActivityPage({
  params,
  searchParams,
}: {
  params: { id: string };
  searchParams: { from?: string | string[]; day?: string | string[] };
}) {
  return <ActivityDetail key={params.id} activityId={params.id} origin={parseActivityOrigin(searchParams.from, searchParams.day)} />;
}
