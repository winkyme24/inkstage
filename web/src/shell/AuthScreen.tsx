import { useQuery } from "@tanstack/react-query";
import { useEffect, useRef, useState } from "react";
import type { FormEvent, ReactNode } from "react";
import { useTranslation } from "react-i18next";
import { ApiError, fieldErrors } from "../api/errors";
import { WarningMark } from "../shared/WarningMark";
import { useApi } from "./api-context";
import styles from "./AuthScreen.module.css";

type PasswordOptions = {
  ready: boolean;
  passwordSet?: boolean;
  networkEnabled?: boolean;
  error?: Error | null;
};

type Props =
  | {
      mode: "shortcut" | "unlock";
      submit: (password: string) => Promise<void>;
      showAdoptedPassword?: boolean;
    }
  | {
      mode: "forced" | "password";
      submit: (current: string, next: string | null) => Promise<void>;
      signOut?: ReactNode;
      options?: PasswordOptions;
    };

export function PasswordSettingsScreen({
  submit,
}: {
  submit: (current: string, next: string | null) => Promise<void>;
}) {
  const api = useApi();
  const settings = useQuery({
    queryKey: ["local-settings"],
    queryFn: async ({ signal }) =>
      (await api.GET("/api/local/settings", { signal })).data,
  });
  return (
    <AuthScreen
      mode="password"
      submit={submit}
      options={{
        ready: Boolean(settings.data),
        passwordSet: settings.data?.password_set,
        networkEnabled: settings.data?.network_enabled,
        error: settings.error,
      }}
    />
  );
}

export function AuthScreen(props: Props) {
  const { t, i18n } = useTranslation();
  const composing = useRef(false);
  const form = useRef<HTMLFormElement>(null);
  const submitting = useRef(false);
  const [pending, setPending] = useState(false);
  const [error, setError] = useState<ApiError>();
  const [passwordMismatch, setPasswordMismatch] = useState(false);
  const [removalNeedsPassword, setRemovalNeedsPassword] = useState(false);
  const currentPassword = useRef<HTMLInputElement>(null);
  const confirmation = useRef<HTMLInputElement>(null);
  const editing = props.mode === "password" || props.mode === "forced";
  const options = "options" in props ? props.options : undefined;
  const hasPassword = props.mode !== "password" || options?.passwordSet;
  const canRemove =
    props.mode === "password" && hasPassword && !options?.networkEnabled;
  const heading =
    props.mode === "shortcut"
      ? t("auth:shortcut")
      : editing
        ? t("auth:passwordSettings")
        : t("auth:unlock");
  const currentField = editing ? "current_password" : "password";
  const fields = error
    ? fieldErrors(error, i18n, [currentField, "new_password"])
    : {};

  useEffect(() => {
    if (!error) return;
    const [field] = Object.keys(
      fieldErrors(error, i18n, [currentField, "new_password"]),
    );
    const input =
      field &&
      form.current?.elements.namedItem(
        field === currentField ? "password" : field,
      );
    if (input instanceof HTMLElement) input.focus();
  }, [currentField, error, i18n]);

  useEffect(() => {
    function protect(event: Event) {
      if (
        [...(form.current?.querySelectorAll("input") ?? [])].some(
          (input) => input.value,
        )
      )
        event.preventDefault();
    }
    window.addEventListener("inkstage:before-asset-reload", protect);
    return () =>
      window.removeEventListener("inkstage:before-asset-reload", protect);
  }, []);

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (props.mode === "shortcut" || composing.current || submitting.current)
      return;
    const remove =
      (event.nativeEvent as SubmitEvent).submitter?.getAttribute("value") ===
      "remove";
    const values = new FormData(event.currentTarget);
    const password = String(values.get("password") ?? "");
    if (remove && !password) {
      setError(undefined);
      setRemovalNeedsPassword(true);
      currentPassword.current?.focus();
      return;
    }
    const newPassword = String(values.get("new_password") ?? "");
    if (
      editing &&
      !remove &&
      newPassword !== String(values.get("confirm_password") ?? "")
    ) {
      setPasswordMismatch(true);
      confirmation.current?.focus();
      return;
    }
    submitting.current = true;
    setPending(true);
    setError(undefined);
    setRemovalNeedsPassword(false);
    try {
      if (props.mode === "unlock") await props.submit(password);
      else if (props.mode === "password" || props.mode === "forced")
        await props.submit(password, remove ? null : newPassword);
    } catch (failure) {
      if (failure instanceof DOMException && failure.name === "AbortError")
        return;
      if (!(failure instanceof ApiError)) throw failure;
      setError(failure);
    } finally {
      submitting.current = false;
      setPending(false);
    }
  }

  return (
    <div className={styles.setup}>
      <section className={styles.panel}>
        <div className={styles.intro}>
          <h1>{heading}</h1>
          {props.mode === "unlock" && props.showAdoptedPassword && (
            <p>{t("auth:adoptedPasswordHint")}</p>
          )}
          {editing && <p>{t("auth:startPasswordHint")}</p>}
          {props.mode === "forced" && <p>{t("auth:replaceStartPassword")}</p>}
          <img className={styles.art} src="/assets/lighthouse.svg" alt="" />
        </div>
        {props.mode === "shortcut" ? (
          <div className={styles.shortcutGuide}>
            <p>{t("auth:shortcutHelp")}</p>
            <strong>{t("auth:windowsShortcut")}</strong>
          </div>
        ) : (
          <form
            ref={form}
            className={styles.form}
            noValidate
            onSubmit={(event) => void submit(event)}
            onCompositionStart={() => {
              composing.current = true;
            }}
            onCompositionEnd={() => {
              composing.current = false;
            }}
            onKeyDown={(event) => {
              if (
                event.key === "Enter" &&
                (composing.current || event.nativeEvent.isComposing)
              )
                event.preventDefault();
            }}
          >
            {hasPassword && (
              <>
                <label htmlFor="password">
                  {editing
                    ? t("auth:currentPassword")
                    : t("auth:passwordSettings")}
                </label>
                <input
                  ref={currentPassword}
                  id="password"
                  name="password"
                  type="password"
                  autoComplete="current-password"
                  required
                  onChange={() => setRemovalNeedsPassword(false)}
                  aria-invalid={
                    Boolean(fields[currentField]) || removalNeedsPassword
                  }
                  aria-describedby={
                    fields[currentField] || removalNeedsPassword
                      ? "password-error"
                      : undefined
                  }
                />
                {(fields[currentField] || removalNeedsPassword) && (
                  <p id="password-error" role="alert">
                    <WarningMark />
                    {removalNeedsPassword
                      ? t("auth:removePasswordNeedsCurrent")
                      : fields[currentField]}
                  </p>
                )}
              </>
            )}
            {editing && (
              <>
                <label htmlFor="new_password">{t("auth:newPassword")}</label>
                <input
                  id="new_password"
                  name="new_password"
                  type="password"
                  autoComplete="new-password"
                  required
                  aria-invalid={Boolean(fields.new_password)}
                  onChange={() => setPasswordMismatch(false)}
                  aria-describedby={
                    fields.new_password
                      ? "new-password-error"
                      : "new-password-hint"
                  }
                />
                {fields.new_password ? (
                  <p id="new-password-error" role="alert">
                    <WarningMark />
                    {fields.new_password}
                  </p>
                ) : (
                  <p id="new-password-hint">{t("auth:newPasswordTooShort")}</p>
                )}
                <label htmlFor="confirm_password">
                  {t("auth:confirmPassword")}
                </label>
                <input
                  ref={confirmation}
                  id="confirm_password"
                  name="confirm_password"
                  type="password"
                  autoComplete="new-password"
                  required
                  onChange={() => setPasswordMismatch(false)}
                  aria-invalid={passwordMismatch}
                  aria-describedby={
                    passwordMismatch ? "confirm-password-error" : undefined
                  }
                />
                {passwordMismatch && (
                  <p id="confirm-password-error" role="alert">
                    <WarningMark />
                    {t("auth:passwordMismatch")}
                  </p>
                )}
                <p>{t("auth:resetPasswordHint")}</p>
              </>
            )}
            {((error && Object.keys(fields).length === 0) ||
              options?.error instanceof ApiError) && (
              <p role="alert">
                <WarningMark />
                {error?.message ?? options?.error?.message}
              </p>
            )}
            <div className={styles.actions}>
              {"signOut" in props && props.signOut}
              <button
                type="submit"
                disabled={
                  pending || (props.mode === "password" && !options?.ready)
                }
              >
                {pending
                  ? t("auth:submitting")
                  : editing
                    ? t("patterns:save")
                    : t("auth:unlock")}
              </button>
            </div>
            {canRemove && (
              <button
                className={styles.remove}
                type="submit"
                value="remove"
                formNoValidate
                disabled={pending}
              >
                {t("auth:removeStartPassword")}
              </button>
            )}
          </form>
        )}
      </section>
    </div>
  );
}
