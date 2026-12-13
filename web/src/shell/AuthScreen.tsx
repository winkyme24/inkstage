import { useEffect, useRef, useState } from "react";
import type { FormEvent } from "react";
import { useTranslation } from "react-i18next";
import { ApiError, fieldErrors } from "../api/errors";
import { WarningMark } from "../shared/WarningMark";
import styles from "./AuthScreen.module.css";

const loginFields = ["email", "password"] as const;
const passwordFields = ["current_password", "new_password"] as const;

interface AuthScreenProps {
  mode: "login" | "password";
  submit: (first: string, second: string) => Promise<void>;
  signOut?: React.ReactNode;
  sessionEnded?: boolean;
  setupCompleted?: boolean;
}

export function AuthScreen({
  mode,
  submit,
  signOut,
  sessionEnded,
  setupCompleted,
}: AuthScreenProps) {
  const { t, i18n } = useTranslation();
  const login = mode === "login";
  const [first, second] = login ? loginFields : passwordFields;
  const form = useRef<HTMLFormElement>(null);
  const composing = useRef(false);
  const submitting = useRef(false);
  const [pending, setPending] = useState(false);
  const [error, setError] = useState<ApiError>();
  const [failures, setFailures] = useState(0);
  const fields = error ? fieldErrors(error, i18n, [first, second]) : {};

  useEffect(() => {
    if (!error) return;
    const [firstInvalid] = Object.keys(
      fieldErrors(error, i18n, [first, second]),
    );
    const input =
      firstInvalid && form.current?.elements.namedItem(firstInvalid);
    if (input instanceof HTMLElement) input.focus();
  }, [error, first, second, i18n]);

  useEffect(() => {
    function protectFormBeforeReload(event: Event) {
      const inputs = Array.from(form.current?.querySelectorAll("input") ?? []);
      if (inputs.some((input) => input.value !== "")) {
        event.preventDefault();
      }
    }
    window.addEventListener(
      "inkstage:before-asset-reload",
      protectFormBeforeReload,
    );
    return () =>
      window.removeEventListener(
        "inkstage:before-asset-reload",
        protectFormBeforeReload,
      );
  }, []);

  async function onSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (composing.current || submitting.current) return;
    const values = new FormData(event.currentTarget);
    submitting.current = true;
    setPending(true);
    setError(undefined);
    try {
      await submit(
        String(values.get(first) ?? ""),
        String(values.get(second) ?? ""),
      );
    } catch (failure) {
      if (failure instanceof DOMException && failure.name === "AbortError")
        return;
      if (!(failure instanceof ApiError)) throw failure;
      setError(failure);
      if (failure.code === "auth.invalid_credentials")
        setFailures((count) => count + 1);
    } finally {
      submitting.current = false;
      setPending(false);
    }
  }

  return (
    <div className={styles.setup}>
      <section className={styles.panel}>
        <div className={styles.intro}>
          <h1>{login ? t("auth:signIn") : t("auth:changePassword")}</h1>
          {login && (sessionEnded || setupCompleted) && (
            <p role="status">
              {setupCompleted
                ? t("setup:accountCreated")
                : t("auth:sessionEnded")}
            </p>
          )}
          {!login && <p>{t("auth:passwordHint")}</p>}
          <img className={styles.art} src="/assets/lighthouse.svg" alt="" />
        </div>
        <form
          ref={form}
          className={styles.form}
          noValidate
          onSubmit={(event) => void onSubmit(event)}
          onCompositionStart={() => {
            composing.current = true;
          }}
          onCompositionEnd={() => {
            composing.current = false;
          }}
          onKeyDown={(event) => {
            if (
              event.key === "Enter" &&
              (composing.current ||
                event.nativeEvent.isComposing ||
                event.keyCode === 229)
            ) {
              event.preventDefault();
            }
          }}
        >
          <label htmlFor={first}>
            {login ? t("auth:email") : t("auth:currentPassword")}
          </label>
          <input
            id={first}
            name={first}
            type={login ? "email" : "password"}
            autoComplete={login ? "username" : "current-password"}
            required
            aria-invalid={Boolean(fields[first])}
            aria-describedby={fields[first] ? first + "-error" : undefined}
          />
          {fields[first] && (
            <p id={first + "-error"} role="alert">
              <WarningMark />
              {fields[first]}
            </p>
          )}
          <label htmlFor={second}>
            {login ? t("auth:password") : t("auth:newPassword")}
          </label>
          <input
            id={second}
            name={second}
            type="password"
            autoComplete={login ? "current-password" : "new-password"}
            required
            aria-invalid={Boolean(fields[second])}
            aria-describedby={fields[second] ? second + "-error" : undefined}
          />
          {fields[second] && (
            <p id={second + "-error"} role="alert">
              <WarningMark />
              {fields[second]}
            </p>
          )}
          {error && Object.keys(fields).length === 0 && (
            <p role="alert">
              <WarningMark />
              {error.message}
            </p>
          )}
          {failures >= 2 && <p>{t("auth:lockHint")}</p>}
          <div className={styles.actions}>
            {signOut}
            <button type="submit" aria-disabled={pending}>
              {pending
                ? t("auth:submitting")
                : login
                  ? t("auth:signIn")
                  : t("auth:changePassword")}
            </button>
          </div>
        </form>
      </section>
    </div>
  );
}
