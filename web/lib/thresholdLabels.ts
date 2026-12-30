import type { ThresholdSource } from "@/lib/types";

export function thresholdSourceLabel(source: ThresholdSource): string {
  switch (source) {
    case "manual": return "Ручное значение";
    case "profile": return "Из профиля";
    case "legacy_profile": return "Общий порог профиля";
    case "env": return "Настройка .env";
    case "builtin_default": return "По умолчанию";
    default: return "Нет значения";
  }
}

export function formatWatts(value: number | null): string {
  return value == null ? "—" : `${String(value).replace(".", ",")} Вт`;
}
