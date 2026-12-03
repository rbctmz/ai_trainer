"use client";

import Link from "next/link";
import type { ComponentProps } from "react";
import { activityDetailHref, activityReturnPath, type ActivityOrigin } from "@/lib/activityNavigation";

type Props = Omit<ComponentProps<typeof Link>, "href" | "onClick"> & {
  activityId: string;
  origin: ActivityOrigin;
};

export function ActivityDetailLink({ activityId, origin, ...props }: Props) {
  return (
    <Link
      {...props}
      href={activityDetailHref(activityId, origin)}
      onClick={(event) => {
        if (event.defaultPrevented || event.button !== 0 || event.metaKey || event.ctrlKey ||
            event.shiftKey || event.altKey || (props.target && props.target !== "_self")) return;
        // Put the source anchor on the history entry the browser returns to.
        const source = activityReturnPath(activityId, origin);
        if (new URL(source, window.location.href).pathname === window.location.pathname) {
          window.history.replaceState(window.history.state, "", source);
        }
      }}
    />
  );
}
