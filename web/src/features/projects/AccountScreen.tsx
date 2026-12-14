import { useQueryClient } from "@tanstack/react-query";
import { useRef, useState } from "react";
import { useTranslation } from "react-i18next";
import { Link } from "react-router";
import { fieldErrors } from "../../api/errors";
import type { components } from "../../api/schema";
import { PrimaryAction } from "../../shared/Actions";
import { Field, FormSection } from "../../shared/Fields";
import { Notice } from "../../shared/Notice";
import { SavedReceipt, useSavedReceipt } from "../../shared/SavedReceipt";
import { AccountPage } from "../../shared/ScreenLayout";
import { saveAccountLocale } from "../../shell/account-preferences";
import { useApi } from "../../shell/api-context";
import { registeredSignIn } from "../../shell/sign-in";
import { useScreenForm } from "./form";
import { projectListKeys } from "./keys";
import styles from "./Projects.module.css";

type Locale = components["schemas"]["Locale"];
const locales: readonly Locale[] = ["en", "zh-CN"];

export function AccountScreen() {
  const { t, i18n } = useTranslation();
  const api = useApi();
  const cache = useQueryClient();
  const [choice, setChoice] = useState<Locale>(
    i18n.language === "zh-CN" ? "zh-CN" : "en",
  );
  const receipt = useSavedReceipt();
  const selector = useRef<HTMLSelectElement>(null);
  const dirty = choice !== i18n.language;
  const form = useScreenForm(dirty);
  const fields = form.error ? fieldErrors(form.error, i18n, ["locale"]) : {};

  async function save() {
    if (!dirty) return;
    receipt.clear();
    await saveAccountLocale(api, choice);
    await i18n.changeLanguage(choice);
    receipt.saved();
    selector.current?.focus();
    void cache.invalidateQueries({ queryKey: projectListKeys.account });
  }

  return (
    <AccountPage title={t("projects:account.title")}>
      <div className={styles.account}>
        <form
          ref={form.element}
          onSubmit={form.submit(save)}
          {...form.composition}
        >
          <FormSection title={t("projects:account.language")}>
            <div className={styles.languageActions}>
              <Field
                label={t("projects:account.language")}
                variant="compact"
                error={fields.locale}
                control={(props) => (
                  <select
                    {...props}
                    ref={selector}
                    value={choice}
                    aria-disabled={form.busy || undefined}
                    onChange={(event) => {
                      if (form.busy) return;
                      const next = locales.find(
                        (locale) => locale === event.currentTarget.value,
                      );
                      if (next) setChoice(next);
                      receipt.clear();
                    }}
                  >
                    {locales.map((locale) => (
                      <option key={locale} value={locale}>
                        {locale === "en"
                          ? t("projects:languages.en")
                          : t("projects:languages.zh-CN")}
                      </option>
                    ))}
                  </select>
                )}
              />
              <PrimaryAction type="submit" aria-disabled={form.busy || !dirty}>
                {form.busy ? t("patterns:saving") : t("patterns:save")}
              </PrimaryAction>
            </div>
            {form.error && !fields.locale && (
              <Notice tone="warning">{form.error.message}</Notice>
            )}
            <SavedReceipt revision={receipt.revision} />
          </FormSection>
        </form>
        {!registeredSignIn() && (
          <FormSection title={t("projects:account.security")}>
            <Link to="/password">{t("auth:passwordSettings")}</Link>
          </FormSection>
        )}
      </div>
    </AccountPage>
  );
}
