import { useId, useState } from "react";
import { useTranslation } from "react-i18next";
import { Link } from "react-router";
import { fieldErrors } from "../../api/errors";
import type { components } from "../../api/schema";
import { Dialog } from "../../shared/Dialog";
import { Field } from "../../shared/Fields";
import { Notice } from "../../shared/Notice";
import { useApi } from "../../shell/api-context";
import { projectPath } from "../../shell/last-project";
import { useScreenForm } from "./form";
import styles from "./Projects.module.css";

type ProjectInput = components["schemas"]["ProjectCreate"];
type ImportResult = components["schemas"]["ImportResult"];

type Close = () => void;

function FormActions({
  form,
  busy,
  disabled,
  label,
  close,
}: {
  form: string;
  busy: boolean;
  disabled?: boolean;
  label: string;
  close: Close;
}) {
  const { t } = useTranslation();
  return (
    <>
      <button type="button" onClick={close} disabled={busy}>
        {t("patterns:cancel")}
      </button>
      <button
        type="submit"
        form={form}
        className={styles.primary}
        disabled={busy || disabled}
      >
        {busy ? t("patterns:saving") : label}
      </button>
    </>
  );
}

export function ProjectNameDialog({
  project,
  close,
  save,
}: {
  project?: components["schemas"]["ProjectOutput"];
  close: Close;
  save: (input: ProjectInput) => Promise<void>;
}) {
  const { t, i18n } = useTranslation();
  const [name, setName] = useState(project?.name ?? "");
  const [writingLanguage, setWritingLanguage] = useState("zh-CN");
  const form = useScreenForm(
    name !== (project?.name ?? "") || writingLanguage !== "zh-CN",
  );
  const fields = form.error
    ? fieldErrors(form.error, i18n, ["name", "writing_language"])
    : {};
  const id = useId();
  const languages = useId();
  return (
    <Dialog
      open
      onOpenChange={(open) => {
        if (!open) close();
      }}
      busy={form.busy}
      title={project ? t("projects:rename") : t("projects:create")}
      actions={
        <FormActions
          form={id}
          busy={form.busy}
          label={project ? t("patterns:save") : t("projects:create")}
          close={close}
        />
      }
    >
      <form
        id={id}
        className={styles.dialogForm}
        {...form.composition}
        onSubmit={form.submit(() =>
          save({ name: name.trim(), writing_language: writingLanguage.trim() }),
        )}
      >
        <Field
          label={t("projects:name")}
          error={fields.name}
          control={(props) => (
            <input
              {...props}
              required
              maxLength={200}
              value={name}
              disabled={form.busy}
              onChange={(event) => setName(event.currentTarget.value)}
            />
          )}
        />
        {!project && (
          <Field
            label={t("projects:writingLanguage")}
            error={fields.writing_language}
            hint={t("projects:writingLanguageHint")}
            control={(props) => (
              <>
                <input
                  {...props}
                  required
                  maxLength={255}
                  list={languages}
                  value={writingLanguage}
                  disabled={form.busy}
                  onChange={(event) =>
                    setWritingLanguage(event.currentTarget.value)
                  }
                />
                <datalist id={languages}>
                  <option value="zh-CN">
                    {t("common:codes.Locale.zh-CN")}
                  </option>
                  <option value="en">{t("common:codes.Locale.en")}</option>
                </datalist>
              </>
            )}
          />
        )}
        {form.error && Object.keys(fields).length === 0 && (
          <Notice tone="warning">{form.error.message}</Notice>
        )}
      </form>
    </Dialog>
  );
}

async function bundleNames(file: File) {
  const names = new Map<string, string>();
  try {
    const bundle: unknown = JSON.parse(await file.text());
    if (!bundle || typeof bundle !== "object") return names;
    const fields = bundle as Record<string, unknown>;
    for (const collection of [fields.entities, fields.outline_nodes]) {
      if (!Array.isArray(collection)) continue;
      for (const record of collection) {
        if (
          !record ||
          typeof record !== "object" ||
          typeof record.id !== "string"
        )
          continue;
        const name = record.name ?? record.title;
        if (typeof name === "string") names.set(record.id, name);
      }
    }
  } catch {
    // The server already imported the bundle; reference IDs still identify omissions.
  }
  return names;
}

export function ProjectImportDialog({
  close,
  changed,
}: {
  close: Close;
  changed: () => void;
}) {
  const { t, i18n } = useTranslation();
  const api = useApi();
  const [file, setFile] = useState<File>();
  const [name, setName] = useState("");
  const [result, setResult] = useState<{
    data: ImportResult;
    names: Map<string, string>;
  }>();
  const form = useScreenForm(!result && (Boolean(file) || name.length > 0));
  const fields = form.error
    ? fieldErrors(form.error, i18n, ["query.name", "name"])
    : {};
  const nameError = fields["query.name"] ?? fields.name;
  const id = useId();

  async function upload() {
    if (!file) return;
    try {
      const { data } = await api.POST("/api/projects/import", {
        params: { query: { name: name.trim() || undefined } },
        headers: { "Content-Type": "application/json" },
        body: {},
        bodySerializer: () => file,
      });
      if (data) {
        changed();
        setResult({
          data,
          names: data.dropped_references.length
            ? await bundleNames(file)
            : new Map(),
        });
      }
    } catch (error) {
      changed();
      throw error;
    }
  }

  return (
    <Dialog
      open
      onOpenChange={(open) => {
        if (!open) close();
      }}
      busy={form.busy}
      title={result ? t("projects:imported") : t("projects:import")}
      description={result ? undefined : t("projects:importDescription")}
      actions={
        result ? (
          <>
            <button type="button" onClick={close}>
              {t("projects:backToList")}
            </button>
            <Link to={projectPath(result.data.project_id)}>
              {t("projects:openImported")}
            </Link>
          </>
        ) : (
          <FormActions
            form={id}
            busy={form.busy}
            disabled={!file}
            label={t("projects:import")}
            close={close}
          />
        )
      }
    >
      {result ? (
        <ImportResultDetails {...result} />
      ) : (
        <form
          id={id}
          noValidate
          className={styles.dialogForm}
          {...form.composition}
          onSubmit={form.submit(upload)}
        >
          <Field
            label={t("projects:bundleFile")}
            control={(props) => (
              <input
                {...props}
                type="file"
                accept=".json,application/json"
                required
                disabled={form.busy}
                onChange={(event) => setFile(event.currentTarget.files?.[0])}
              />
            )}
          />
          <Field
            label={t("projects:optionalName")}
            error={nameError}
            control={(props) => (
              <input
                {...props}
                maxLength={200}
                value={name}
                disabled={form.busy}
                onChange={(event) => setName(event.currentTarget.value)}
              />
            )}
          />
          {form.error && !nameError && (
            <Notice tone="warning">
              {form.error.code === "validation_failed" && (
                <p>{t("projects:importInvalid")}</p>
              )}
              {form.error.message}
            </Notice>
          )}
        </form>
      )}
    </Dialog>
  );
}

function ImportResultDetails({
  data,
  names,
}: {
  data: ImportResult;
  names: Map<string, string>;
}) {
  const { t, i18n } = useTranslation();
  const number = new Intl.NumberFormat(i18n.language);
  const counts = [
    [t("projects:counts.outline"), data.counts.outline_nodes],
    [t("projects:counts.cards"), data.counts.entities],
    [t("projects:counts.ideas"), data.counts.ideas],
    [t("projects:counts.rules"), data.counts.rules],
    [t("projects:counts.revisions"), data.counts.entity_revisions],
  ] as const;
  return (
    <div role="status">
      <ul>
        {counts.map(([label, count]) =>
          count === undefined ? null : (
            <li key={label}>
              {t("projects:count", { label, number: number.format(count) })}
            </li>
          ),
        )}
      </ul>
      {data.dropped_references.length > 0 && (
        <section>
          <h3>{t("projects:droppedTitle")}</h3>
          <ul>
            {data.dropped_references.map(({ record, field, target }, index) => (
              <li key={record + field + target + index}>
                {t("projects:dropped", {
                  record: names.get(record) ?? record.slice(0, 8),
                  field,
                  target: names.get(target) ?? target.slice(0, 8),
                })}
              </li>
            ))}
          </ul>
        </section>
      )}
    </div>
  );
}
