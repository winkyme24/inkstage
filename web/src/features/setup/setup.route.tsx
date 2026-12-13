import { useEffect, useRef, useState } from "react";
import { Link, Navigate, useNavigate } from "react-router";
import { useTranslation } from "react-i18next";
import { ApiError } from "../../api/errors";
import { ErrorState, LoadingState } from "../../shared/RegionStates";
import { AccountHeader } from "../../shell/AppFrame";
import { registerSetupRoute } from "../../shell/routes";
import type { SetupScreenProps } from "../../shell/routes";
import { useSignedInUser } from "../../shell/user-context";
import paper from "../../shell/AuthScreen.module.css";
import { AccountStep } from "./AccountStep";
import { KeyStep } from "./KeyStep";
import type { KeyProgress } from "./KeyStep";
import { ProjectStep } from "./ProjectStep";
import { useModelsAvailable, useProjectsAvailable } from "./availability";
import styles from "./Setup.module.css";

type Step = "account" | "key" | "project";
const steps = ["account", "key", "project"] as const;
const markers = ["①", "②", "③"];

function Progress({
  step,
  keyProgress,
}: {
  step?: Step;
  keyProgress: KeyProgress;
}) {
  const { t } = useTranslation();
  const labels = [
    t("setup:accountStep"),
    t("setup:keyStep"),
    t("setup:projectStep"),
  ];
  const current = step ? steps.indexOf(step) : -1;
  return (
    <ol
      className={styles.progress}
      aria-label={t("setup:progress")}
      role="list"
    >
      {steps.map((item, index) => (
        <li key={item} aria-current={item === step ? "step" : undefined}>
          <span aria-hidden="true">
            {index < current && (item !== "key" || keyProgress === "ready")
              ? "✓"
              : markers[index]}
          </span>{" "}
          {labels[index]}
          {item === "key" && index < current && keyProgress === "skipped" && (
            <small>{t("setup:skipped")}</small>
          )}
          {item === "key" && index < current && keyProgress === "not-ready" && (
            <small>{t("setup:keyNotReady")}</small>
          )}
        </li>
      ))}
    </ol>
  );
}

function AccountHint({ fallback }: { fallback: string }) {
  const { t } = useTranslation();
  const user = useSignedInUser();
  const keysAvailable = useModelsAvailable(user.id);
  return keysAvailable.data === false ? t("setup:noModelKey") : fallback;
}

function SetupOffer({ dismiss }: { dismiss: () => void }) {
  const { t } = useTranslation();
  const user = useSignedInUser();
  const key = useModelsAvailable(user.id);
  const project = useProjectsAvailable(user.id);
  if (key.data !== false && project.data !== false) return null;
  return (
    <aside className={styles.offer} aria-label={t("setup:progress")}>
      <Link to="/setup">{t("setup:resume")}</Link>
      <button type="button" className={styles.quiet} onClick={dismiss}>
        {t("setup:dismiss")}
      </button>
    </aside>
  );
}

function SetupScreen({
  user,
  token,
  accountReady,
  returnToSignIn,
  dismissOffer,
}: SetupScreenProps) {
  const { t } = useTranslation();
  const navigate = useNavigate();
  const key = useModelsAvailable(user?.id);
  const project = useProjectsAvailable(user?.id);
  const [active, setActive] = useState<Step>();
  const [keyProgress, setKeyProgress] = useState<KeyProgress>();
  const title = useRef<HTMLHeadingElement>(null);
  const step = user
    ? (active ?? (key.data === false ? "key" : "project"))
    : "account";
  const failure = key.error ?? project.error;
  const unavailable =
    user && !active && failure instanceof ApiError ? failure : undefined;
  const waiting = Boolean(
    user && !active && !unavailable && (key.isPending || project.isPending),
  );
  const loadingOrFailed = waiting || Boolean(unavailable);
  useEffect(() => {
    if (
      user &&
      !active &&
      !loadingOrFailed &&
      (key.data === false || project.data === false)
    ) {
      setActive(step);
    }
  }, [user, active, loadingOrFailed, key.data, project.data, step]);
  useEffect(() => {
    if (step !== "key" || loadingOrFailed) title.current?.focus();
  }, [step, loadingOrFailed]);
  if (user && !active && key.data === true && project.data === true)
    return <Navigate to="/projects" replace />;

  const heading = loadingOrFailed
    ? t("setup:progress")
    : step === "account"
      ? t("setup:accountTitle")
      : step === "key"
        ? t("setup:keyTitle")
        : t("setup:projectStep");
  const description =
    step === "account"
      ? t("setup:accountIntro")
      : step === "key"
        ? t("setup:keyIntro")
        : t("setup:projectIntro");
  return (
    <>
      <AccountHeader>
        <Progress
          step={loadingOrFailed ? undefined : step}
          keyProgress={keyProgress ?? (key.data ? "ready" : "not-ready")}
        />
      </AccountHeader>
      <main id="main" className={paper.setup}>
        <section className={paper.panel}>
          <div className={paper.intro}>
            <h1 className={styles.heading} ref={title} tabIndex={-1}>
              {heading}
            </h1>
            {!loadingOrFailed && <p>{description}</p>}
            {step === "account" && <p>{t("setup:passwordRecovery")}</p>}
            <img className={paper.art} src="/assets/lighthouse.svg" alt="" />
          </div>
          <div className={styles.content}>
            {unavailable ? (
              <ErrorState
                message={unavailable.message}
                heading="h2"
                retry={() => {
                  if (key.isError) void key.refetch();
                  if (project.isError) void project.refetch();
                }}
              />
            ) : waiting ? (
              <LoadingState />
            ) : !user ? (
              <AccountStep
                token={token}
                returnToSignIn={returnToSignIn}
                accountReady={async (account) => {
                  setActive("key");
                  await accountReady(account);
                }}
              />
            ) : step === "key" ? (
              <KeyStep
                next={(status) => {
                  setKeyProgress(status);
                  if (project.data) {
                    dismissOffer();
                    void navigate("/projects", { replace: true });
                  } else {
                    setActive("project");
                  }
                }}
              />
            ) : (
              <ProjectStep finish={dismissOffer} />
            )}
          </div>
        </section>
      </main>
    </>
  );
}

registerSetupRoute({
  path: "/setup",
  Screen: SetupScreen,
  Offer: SetupOffer,
  AccountHint,
});
