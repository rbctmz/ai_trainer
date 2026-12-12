import { BackupsSection } from "@/components/settings/BackupsSection";
import { ConnectionsSection } from "@/components/settings/ConnectionsSection";

export default function SettingsPage() {
  return (
    <main className="space-y-5">
      <h1 className="text-2xl font-bold text-ink">Настройки</h1>
      <ConnectionsSection />
      <BackupsSection />
    </main>
  );
}
