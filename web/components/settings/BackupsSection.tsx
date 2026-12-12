"use client";

import { useEffect, useRef } from "react";
import {
  BackupStatusView,
  CloudBackupStatusView,
  useBackupStatuses,
} from "@/components/BackupStatusBanner";

/**
 * Full backup diagnostics (#875, variant A): the only place with the local
 * retry action. The layout strip above links here; statuses come from the
 * single provider in the root layout (one subscription, one retry owner).
 */
export function BackupsSection() {
  const { local, localError, localLoading, cloud, cloudError, cloudLoading, pending, retryError, retry } =
    useBackupStatuses();
  const headingRef = useRef<HTMLHeadingElement>(null);

  useEffect(() => {
    if (window.location.hash === "#backups") headingRef.current?.focus();
  }, []);

  return (
    <section id="backups" aria-labelledby="settings-backups-heading" className="mt-6 scroll-mt-4">
      <h2
        ref={headingRef}
        id="settings-backups-heading"
        tabIndex={-1}
        className="text-base font-semibold text-ink focus-visible:outline focus-visible:outline-accent"
      >
        Резервные копии
      </h2>
      <p className="mt-1 text-sm text-ink-soft">
        Локальная и облачная копии: время снимков, проверок и восстановления. Повтор проверки: если данные изменились с последней копии — создаёт свежую копию, затем очищает старые по политике хранения.
      </p>
      <div className="mt-3">
        <BackupStatusView
          status={local}
          loading={localLoading}
          pending={pending}
          retryError={retryError}
          onRetry={retry}
        />
        <CloudBackupStatusView status={cloud} loading={cloudLoading} />
      </div>
    </section>
  );
}
