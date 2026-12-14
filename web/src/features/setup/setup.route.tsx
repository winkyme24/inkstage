import { useEffect, useRef, useState } from "react";
import { useNavigate } from "react-router";
import { useTranslation } from "react-i18next";
import { ApiError } from "../../api/errors";
import { ErrorState, LoadingState } from "../../shared/RegionStates";
import { AccountHeader } from "../../shell/AppFrame";
import { saveAccountLocale } from "../../shell/account-preferences";
import { useApi } from "../../shell/api-context";
import { registerSetupRoute } from "../../shell/routes";
import type { SetupScreenProps } from "../../shell/routes";
import { useSignedInUser } from "../../shell/user-context";
import paper from "../../shell/AuthScreen.module.css";
import { KeyStep } from "./KeyStep";
import type { KeyProgress } from "./KeyStep";
import { ProjectStep } from "./ProjectStep";
import { useModelsAvailable, useProjectsAvailable } from "./availability";
import { useSetupForm } from "./useSetupForm";
import styles from "./Setup.module.css";

type Step = "language" | "key" | "project";
const steps = ["language", "key", "project"] as const;

function AccountHint({ fallback }: { fallback: string }) {
  const { t } = useTranslation();
  const user = useSignedInUser();
  const keysAvailable = useModelsAvailable(user.id);
  return keysAvailable.data === false ? t("setup:noModelKey") : fallback;
}

function SetupScreen({ user, finish }: SetupScreenProps) {
  const { t, i18n } = useTranslation();
  const api = useApi();
  const navigate = useNavigate();
  const form = useSetupForm();
  const key = useModelsAvailable(user.id);
  const project = useProjectsAvailable(user.id);
  const [step, setStep] = useState<Step>(user.first_run ? "language" : "key");
  const [keyProgress, setKeyProgress] = useState<KeyProgress>();
  const title = useRef<HTMLHeadingElement>(null);
  const error = key.error ?? project.error;
  const waiting = key.isPending || project.isPending;
  const names = {
    language: t("projects:account.language"),
    key: t("setup:keyTitle"),
    project: t("setup:projectStep"),
  };
  useEffect(() => {
    if (step !== "key") title.current?.focus();
  }, [step]);

  async function chooseLanguage(values: FormData) {
    const locale = values.get("locale") === "zh-CN" ? "zh-CN" : "en";
    await saveAccountLocale(api, locale);
    await i18n.changeLanguage(locale);
    setStep(key.data ? "project" : "key");
  }

  async function openProjects() {
    await finish();
    void navigate("/projects", { replace: true });
  }

  return (
    <>
      <AccountHeader>
        <ol
          className={styles.progress}
          aria-label={t("setup:progress")}
          role="list"
        >
          {steps.map((item) => (
            <li key={item} aria-current={item === step ? "step" : undefined}>
              {names[item]}
              {item === "key" &&
                step === "project" &&
                keyProgress === "skipped" && (
                  <small>{t("setup:skipped")}</small>
                )}
              {item === "key" &&
                step === "project" &&
                keyProgress === "not-ready" && (
                  <small>{t("setup:keyNotReady")}</small>
                )}
            </li>
          ))}
        </ol>
      </AccountHeader>
      <main id="main" className={paper.setup}>
        <section className={paper.panel}>
          <div className={paper.intro}>
            <h1 className={styles.heading} ref={title} tabIndex={-1}>
              {step === "language" ? t("setup:welcome") : names[step]}
            </h1>
            {step === "language" && <p>{t("setup:welcomeHelp")}</p>}
            {step === "key" && <p>{t("setup:keyIntro")}</p>}
            {step === "project" && !project.data && (
              <p>{t("setup:projectIntro")}</p>
            )}
            <img className={paper.art} src="/assets/lighthouse.svg" alt="" />
          </div>
          <div className={styles.content}>
            {error instanceof ApiError ? (
              <ErrorState
                message={error.message}
                heading="h2"
                retry={() => {
                  if (key.isError) void key.refetch();
                  if (project.isError) void project.refetch();
                }}
              />
            ) : step === "language" ? (
              <form
                className={styles.fields}
                onSubmit={form.submit(chooseLanguage)}
              >
                <fieldset
                  className={styles.languageChoices}
                  aria-label={names.language}
                >
                  {(["zh-CN", "en"] as const).map((locale) => (
                    <label key={locale} lang={locale}>
                      <input
                        type="radio"
                        name="locale"
                        value={locale}
                        checked={i18n.language === locale}
                        disabled={form.busy}
                        onChange={() => void i18n.changeLanguage(locale)}
                      />
                      {locale === "zh-CN"
                        ? t("projects:languages.zh-CN", { lng: "zh-CN" })
                        : t("projects:languages.en", { lng: "en" })}
                    </label>
                  ))}
                </fieldset>
                {form.error && <p role="alert">{form.error.message}</p>}
                <button
                  type="submit"
                  className={`${styles.primary} ${styles.languageContinue}`}
                  disabled={form.busy || waiting}
                >
                  {t("setup:continue")}
                </button>
              </form>
            ) : waiting ? (
              <LoadingState />
            ) : step === "key" ? (
              <KeyStep
                next={(status) => {
                  setKeyProgress(status);
                  setStep("project");
                }}
              />
            ) : project.data ? (
              <form onSubmit={form.submit(openProjects)}>
                {form.error && <p role="alert">{form.error.message}</p>}
                <button
                  type="submit"
                  className={styles.primary}
                  disabled={form.busy}
                >
                  {t("setup:continue")}
                </button>
              </form>
            ) : (
              <ProjectStep finish={finish} />
            )}
          </div>
        </section>
      </main>
    </>
  );
}

registerSetupRoute({ path: "/setup", Screen: SetupScreen, AccountHint });
