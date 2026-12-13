import { keys } from "../../api/keys";

const usage = [...keys.account, "usage"] as const;

export const usageKeys = {
  summary: (month: string) => [...usage, "summary", month] as const,
  actions: (offset: number) => [...usage, "actions", offset] as const,
  action: (actionId: string) => [...usage, "action", actionId] as const,
};
