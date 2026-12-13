import { useQueryClient } from "@tanstack/react-query";
import { useId, useState } from "react";
import { useNavigate } from "react-router";
import { useTranslation } from "react-i18next";
import { fieldErrors } from "../../api/errors";
import { keys } from "../../api/keys";
import { Dialog } from "../../shared/Dialog";
import { Field } from "../../shared/Fields";
import { Notice } from "../../shared/Notice";
import { useApi } from "../../shell/api-context";
import { projectPath } from "../../shell/last-project";
import {
  rememberDroppedReferences,
  writingLanguages,
} from "../projects/public";
import { useSetupForm } from "./useSetupForm";
import styles from "./Setup.module.css";

function ImportProject({
  close,
  openProject,
  refresh,
}: {
  close: () => void;
  openProject: (id: string) => void;
  refresh: () => void;
}) {
  const { t } = useTranslation();
  const api = useApi();
  const form = useSetupForm();
  const [file, setFile] = useState<File>();
  const id = useId();
  return (
    <Dialog
      open
      title={t("setup:import")}
      description={t("setup:importHelp")}
      busy={form.busy}
      onOpenChange={(open) => {
        if (!open) close();
      }}
      actions={
        <>
          <button
            type="button"
            className={styles.quiet}
            onClick={close}
            disabled={form.busy}
          >
            {t("patterns:cancel")}
          </button>
          <button
            form={id}
            type="submit"
            className={styles.primary}
            disabled={form.busy || !file}
          >
            {t("setup:import")}
          </button>
        </>
      }
    >
      <form
        id={id}
        className={styles.fields}
        noValidate
        {...form.events}
        onSubmit={form.submit(async () => {
          if (!file) return false;
          try {
            const { data } = await api.POST("/api/projects/import", {
              headers: { "Content-Type": "application/json" },
              body: {},
              bodySerializer: () => file,
            });
            if (data) {
              await rememberDroppedReferences(data, file);
              openProject(data.project_id);
            }
          } finally {
            refresh();
          }
        })}
      >
        <Field
          label={t("setup:projectFile")}
          control={(props) => (
            <input
              {...props}
              name="bundle"
              type="file"
              accept=".json,application/json"
              required
              disabled={form.busy}
              onChange={(event) => setFile(event.currentTarget.files?.[0])}
            />
          )}
        />
        {form.error && (
          <Notice tone="warning">
            {form.error.code === "validation_failed"
              ? t("projects:importInvalid")
              : form.error.code === "import.unsupported_version"
                ? t("projects:importUpgrade")
                : form.error.message}
          </Notice>
        )}
      </form>
    </Dialog>
  );
}

export function ProjectStep({ finish }: { finish: () => void }) {
  const { t, i18n } = useTranslation();
  const api = useApi();
  const cache = useQueryClient();
  const navigate = useNavigate();
  const form = useSetupForm();
  const [importing, setImporting] = useState(false);
  const [writingLanguage, setWritingLanguage] = useState("zh-CN");
  const fields = form.error
    ? fieldErrors(form.error, i18n, ["name", "writing_language"])
    : {};

  function refresh() {
    void cache.invalidateQueries({ queryKey: keys.projects });
  }

  function openProject(id: string) {
    finish();
    void navigate(projectPath(id), { replace: true });
  }

  return (
    <>
      <form
        className={styles.fields}
        {...form.events}
        onSubmit={form.submit(async (values) => {
          try {
            const { data } = await api.POST("/api/projects", {
              body: {
                name: String(values.get("name") ?? "").trim(),
                writing_language:
                  writingLanguage === "other"
                    ? String(values.get("custom_language") ?? "").trim()
                    : writingLanguage,
              },
            });
            if (data) openProject(data.id);
          } finally {
            refresh();
          }
        })}
      >
        <Field
          label={t("setup:projectName")}
          error={fields.name}
          control={(props) => (
            <input
              {...props}
              name="name"
              required
              maxLength={200}
              disabled={form.busy}
            />
          )}
        />
        <Field
          label={t("setup:writingLanguage")}
          error={
            writingLanguage !== "other" ? fields.writing_language : undefined
          }
          control={(props) => (
            <select
              {...props}
              name="writing_language"
              value={writingLanguage}
              disabled={form.busy}
              onChange={(event) =>
                setWritingLanguage(event.currentTarget.value)
              }
            >
              {writingLanguages(t, i18n.language).map(({ code, label }) => (
                <option key={code} value={code}>
                  {label}
                </option>
              ))}
              <option value="other">{t("projects:languages.other")}</option>
            </select>
          )}
        />
        {writingLanguage === "other" && (
          <Field
            label={t("projects:writingLanguageCode")}
            hint={t("projects:writingLanguageHint")}
            error={fields.writing_language}
            control={(props) => (
              <input
                {...props}
                name="custom_language"
                required
                disabled={form.busy}
              />
            )}
          />
        )}
        <div className={styles.migration}>
          <Notice>
            {t("setup:migration")} {t("transfer:exclusions")}
          </Notice>
        </div>
        {form.error && Object.keys(fields).length === 0 && (
          <Notice tone="warning">{form.error.message}</Notice>
        )}
        <div className={styles.actions}>
          <button
            type="button"
            className={styles.quiet}
            disabled={form.busy}
            onClick={() => {
              finish();
              void navigate("/projects", { replace: true });
            }}
          >
            {t("setup:skip")}
          </button>
          <button
            type="button"
            disabled={form.busy}
            onClick={() => setImporting(true)}
          >
            {t("setup:import")}
          </button>
          <button
            type="submit"
            className={styles.primary}
            aria-disabled={form.busy || undefined}
          >
            {form.busy ? t("patterns:saving") : t("setup:createProject")}
          </button>
        </div>
      </form>
      {importing && (
        <ImportProject
          close={() => setImporting(false)}
          openProject={openProject}
          refresh={refresh}
        />
      )}
    </>
  );
}
