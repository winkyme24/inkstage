import { keys } from "../../api/keys";

export const setupKeys = {
  credentials: (userId: string) => [userId, "credentials", "setup"] as const,
  presets: (userId: string, locale: string) =>
    [userId, "presets", locale] as const,
  projects: (userId: string) => [...keys.projects, "setup", userId] as const,
};
