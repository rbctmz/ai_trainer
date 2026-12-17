import type { ThresholdSource } from "@/lib/types";

export function thresholdSourceLabel(source: ThresholdSource): string {
  switch (source) {
    case "manual": return "Ручное значение";
    case "profile": return "Импортированный профиль";
    case "env": return "Настройка .env";
    case "builtin_default": return "Значение по умолчанию";
    default: return "Нет значения";
  }
}
