import { keys } from "../../api/keys";

export const setupKeys = {
  credentials: (userId: string) => [userId, "credentials", "setup"] as const,
  projects: (userId: string) => [...keys.projects, "setup", userId] as const,
};
