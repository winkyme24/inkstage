import { createContext, useContext } from "react";
import type { Api } from "../api/client";

export const ApiContext = createContext<Api | null>(null);

export function useApi() {
  const api = useContext(ApiContext);
  if (!api) throw new Error("The API requires an app provider.");
  return api;
}
