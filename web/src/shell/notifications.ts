import { createContext, useContext } from "react";
import type { ApiError } from "../api/errors";

export type Notice = {
  message: string;
  failure?: boolean;
  undo?: () => Promise<void> | void;
};

export interface Notify {
  saved(): void;
  adopted(undo: NonNullable<Notice["undo"]>): void;
  couldNotSave(error?: ApiError): void;
}

export const NotifyContext = createContext<Notify | null>(null);

export function useNotify() {
  const notify = useContext(NotifyContext);
  if (!notify) throw new Error("Notifications require an app provider.");
  return notify;
}
