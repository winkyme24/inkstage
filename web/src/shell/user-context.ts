import { createContext, useContext } from "react";
import type { User } from "./session-types";

export const UserContext = createContext<User | null>(null);

export function useSignedInUser() {
  const user = useContext(UserContext);
  if (!user) throw new Error("An authenticated route is required.");
  return user;
}
