import { ThresholdsSection } from "@/components/settings/ThresholdsSection";
import { BackupsSection } from "@/components/settings/BackupsSection";
import { ConnectionsSection } from "@/components/settings/ConnectionsSection";
import { CoverageSection } from "@/components/settings/CoverageSection";

export default function SettingsPage() {
  return (
    <main className="space-y-5">
      <h1 className="text-2xl font-bold text-ink">Настройки</h1>
      <ConnectionsSection />
      <BackupsSection />
      <ThresholdsSection />
      <CoverageSection />
    </main>
  );
}
