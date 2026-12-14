import type { ComponentType, ReactNode } from "react";
import type { Api } from "../api/client";
import { setSessionKeyStorage } from "../api/session-key";
import type { SessionKeyStorage } from "../api/session-key";
import type { SessionUser } from "./session-types";

type SignInRegistration = {
  Screen: ComponentType<{ signedIn: (key: string | null) => boolean }>;
  sessionKey: SessionKeyStorage;
  signOut: { labelKey: string; perform: (api: Api) => Promise<void> };
  Gate?: ComponentType<{
    user: SessionUser;
    children: ReactNode;
    refresh: () => void;
    signOut: ReactNode;
  }>;
};

let registration: SignInRegistration | undefined;

export function registerSignIn(signIn: SignInRegistration) {
  if (registration) {
    throw new Error("Only one extension may register a sign-in screen");
  }
  setSessionKeyStorage(signIn.sessionKey);
  registration = signIn;
}

export function registeredSignIn() {
  return registration;
}
