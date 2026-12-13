import { useState } from "react";
import { useTranslation } from "react-i18next";
import { ApiError, fieldErrors } from "../../api/errors";
import { Field } from "../../shared/Fields";
import { Notice } from "../../shared/Notice";
import { useApi } from "../../shell/api-context";
import type { SetupScreenProps } from "../../shell/routes";
import { useSetupForm } from "./useSetupForm";
import styles from "./Setup.module.css";

export function AccountStep({
  token,
  accountReady,
  returnToSignIn,
}: Pick<SetupScreenProps, "token" | "accountReady" | "returnToSignIn">) {
  const { t, i18n } = useTranslation();
  const api = useApi();
  const form = useSetupForm();
  const [expired, setExpired] = useState<string>();
  const [passwordError, setPasswordError] = useState<string>();
  const [locale, setLocale] = useState<"en" | "zh-CN">(
    i18n.language === "zh-CN" ? "zh-CN" : "en",
  );
  const fields = form.error
    ? fieldErrors(form.error, i18n, [
        "locale",
        "email",
        "display_name",
        "password",
      ])
    : {};

  const linkExpired = !token.current && expired;
  if (!token.current && !linkExpired)
    return <p>{t("setup:missingToken", { command: "create-admin" })}</p>;

  return (
    <form
      className={styles.fields}
      {...form.events}
      onSubmit={form.submit(async (values, element) => {
        setPasswordError(undefined);
        const submittedToken = token.current;
        if (!submittedToken) return false;
        const password = String(values.get("password") ?? "");
        if (
          Array.from(password).length < 10 ||
          password !== values.get("confirmation")
        ) {
          setPasswordError(
            Array.from(password).length < 10 ? "short" : "mismatch",
          );
          const invalid = element.elements.namedItem(
            Array.from(password).length < 10 ? "password" : "confirmation",
          );
          if (invalid instanceof HTMLInputElement) invalid.focus();
          return false;
        }
        try {
          const { data } = await api.POST("/api/setup", {
            body: {
              token: submittedToken,
              locale,
              email: String(values.get("email") ?? "").trim(),
              display_name: String(values.get("display_name") ?? "").trim(),
              password,
            },
          });
          if (data) {
            element.reset();
            await accountReady(data);
          }
        } catch (failure) {
          if (
            failure instanceof ApiError &&
            failure.code === "setup.token_expired"
          ) {
            if (token.current === submittedToken) {
              token.current = undefined;
              for (const name of ["password", "confirmation"]) {
                const input = element.elements.namedItem(name);
                if (input instanceof HTMLInputElement) input.value = "";
              }
              setExpired(failure.message);
            }
            return false;
          } else if (failure instanceof ApiError && failure.status === 404) {
            await returnToSignIn();
          } else {
            throw failure;
          }
        }
      })}
    >
      <Field
        label={t("setup:interfaceLanguage")}
        error={fields.locale}
        control={(props) => (
          <select
            {...props}
            value={locale}
            disabled={form.busy}
            onChange={(event) => {
              const value = event.target.value === "zh-CN" ? "zh-CN" : "en";
              setLocale(value);
              void i18n.changeLanguage(value);
            }}
          >
            <option value="zh-CN">{t("common:codes.Locale.zh-CN")}</option>
            <option value="en">{t("common:codes.Locale.en")}</option>
          </select>
        )}
      />
      <Field
        label={t("auth:email")}
        error={fields.email}
        control={(props) => (
          <input
            {...props}
            name="email"
            type="email"
            autoComplete="username"
            required
            maxLength={254}
            disabled={form.busy}
          />
        )}
      />
      <Field
        label={t("setup:displayName")}
        error={fields.display_name}
        control={(props) => (
          <input
            {...props}
            name="display_name"
            autoComplete="nickname"
            required
            maxLength={120}
            disabled={form.busy}
          />
        )}
      />
      <Field
        label={t("auth:password")}
        error={
          passwordError === "short"
            ? t("auth:newPasswordTooShort")
            : fields.password
        }
        control={(props) => (
          <input
            {...props}
            name="password"
            type="password"
            autoComplete="new-password"
            placeholder={t("setup:passwordHint")}
            required
            disabled={form.busy}
          />
        )}
      />
      <Field
        label={t("setup:confirmation")}
        error={
          passwordError === "mismatch" ? t("setup:passwordMismatch") : undefined
        }
        control={(props) => (
          <input
            {...props}
            name="confirmation"
            type="password"
            autoComplete="new-password"
            placeholder={t("setup:confirmationHint")}
            required
            disabled={form.busy}
          />
        )}
      />
      {linkExpired && <Notice tone="warning">{linkExpired}</Notice>}
      {form.error && Object.keys(fields).length === 0 && (
        <Notice tone="warning">{form.error.message}</Notice>
      )}
      <div className={styles.actions}>
        <button
          type="submit"
          className={styles.primary}
          disabled={Boolean(linkExpired)}
          aria-disabled={form.busy || undefined}
        >
          {form.busy ? t("patterns:saving") : t("setup:next")}
        </button>
      </div>
    </form>
  );
}
