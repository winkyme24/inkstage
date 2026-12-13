import { useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { useTranslation } from "react-i18next";
import { Link } from "react-router";
import { fieldErrors } from "../../api/errors";
import type { components } from "../../api/schema";
import { Field, FormSection } from "../../shared/Fields";
import { Notice } from "../../shared/Notice";
import { AccountPage } from "../../shared/ScreenLayout";
import { useApi } from "../../shell/api-context";
import { useSignedInUser } from "../../shell/user-context";
import { useScreenForm } from "./form";
import { projectListKeys } from "./keys";
import styles from "./Projects.module.css";

type Locale = components["schemas"]["Locale"];
const locales: readonly Locale[] = ["en", "zh-CN"];

export function AccountScreen() {
  const { t, i18n } = useTranslation();
  const account = useSignedInUser();
  const api = useApi();
  const cache = useQueryClient();
  const [choice, setChoice] = useState<Locale>(
    i18n.language === "zh-CN" ? "zh-CN" : "en",
  );
  const [saved, setSaved] = useState(false);
  const dirty = choice !== i18n.language;
  const form = useScreenForm(dirty);
  const fields = form.error ? fieldErrors(form.error, i18n, ["locale"]) : {};

  async function save() {
    if (!dirty) return;
    setSaved(false);
    const { data } = await api.PATCH("/api/me", { body: { locale: choice } });
    if (data) {
      await i18n.changeLanguage(data.locale);
      setChoice(data.locale);
      setSaved(true);
      void cache.invalidateQueries({ queryKey: projectListKeys.account });
    }
  }

  return (
    <AccountPage title={t("projects:account.title")}>
      <div className={styles.account}>
        <p>
          {t("projects:account.displayName", { name: account.display_name })}
        </p>
        <form onSubmit={form.submit(save)} {...form.composition}>
          <FormSection title={t("projects:account.language")}>
            <Field
              label={t("projects:account.locale")}
              error={fields.locale}
              control={(props) => (
                <select
                  {...props}
                  value={choice}
                  disabled={form.busy}
                  onChange={(event) => {
                    const next = locales.find(
                      (locale) => locale === event.currentTarget.value,
                    );
                    if (next) setChoice(next);
                    setSaved(false);
                  }}
                >
                  {locales.map((locale) => (
                    <option key={locale} value={locale}>
                      {t(`common:codes.Locale.${locale}`)}
                    </option>
                  ))}
                </select>
              )}
            />
            {form.error && !fields.locale && (
              <Notice tone="warning">{form.error.message}</Notice>
            )}
            {saved && !dirty && (
              <Notice tone="success">{t("patterns:saved")}</Notice>
            )}
            <div className={styles.formActions}>
              <button
                className={styles.primary}
                type="submit"
                disabled={form.busy || !dirty}
              >
                {form.busy ? t("patterns:saving") : t("patterns:save")}
              </button>
            </div>
          </FormSection>
        </form>
        <section>
          <h2>{t("projects:account.security")}</h2>
          <Link to="/password">{t("auth:changePassword")}</Link>
        </section>
      </div>
    </AccountPage>
  );
}
