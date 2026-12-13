import { useId, useRef, useState } from "react";
import { useTranslation } from "react-i18next";
import { fieldErrors } from "../../api/errors";
import type { components } from "../../api/schema";
import { PrimaryAction, PrimaryLink, QuietAction } from "../../shared/Actions";
import { ConfirmDialog, Dialog } from "../../shared/Dialog";
import { Field } from "../../shared/Fields";
import { Notice } from "../../shared/Notice";
import { useApi } from "../../shell/api-context";
import { projectPath } from "../../shell/last-project";
import { useScreenForm } from "./form";
import { writingLanguages } from "./languages";
import { bundleLabels, DroppedReferences } from "./import-report";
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
      <QuietAction onClick={close} disabled={busy}>
        {t("patterns:cancel")}
      </QuietAction>
      <PrimaryAction
        type="submit"
        form={form}
        aria-disabled={busy || undefined}
        disabled={disabled}
      >
        {busy ? t("patterns:saving") : label}
      </PrimaryAction>
    </>
  );
}

export function ProjectNameDialog({
  project,
  close,
  save,
  restoreFocus,
}: {
  project?: components["schemas"]["ProjectOutput"];
  close: Close;
  save: (input: ProjectInput) => Promise<void>;
  restoreFocus?: () => HTMLElement | null;
}) {
  const { t, i18n } = useTranslation();
  const [name, setName] = useState(project?.name ?? "");
  const languages = writingLanguages(t, i18n.language);
  const defaultLanguage = languages[0]!.code;
  const [writingLanguage, setWritingLanguage] =
    useState<string>(defaultLanguage);
  const [customLanguage, setCustomLanguage] = useState("");
  const [discarding, setDiscarding] = useState(false);
  const initialFocus = useRef<HTMLInputElement>(null);
  const dirty =
    name !== (project?.name ?? "") || writingLanguage !== defaultLanguage;
  const form = useScreenForm(dirty);
  const gone = Boolean(project && form.error?.code === "not_found");
  const fields = form.error
    ? fieldErrors(form.error, i18n, ["name", "writing_language"])
    : {};
  const id = useId();
  function requestClose() {
    if (dirty && !gone) setDiscarding(true);
    else close();
  }
  return (
    <>
      <Dialog
        open
        onOpenChange={(open) => {
          if (!open) requestClose();
        }}
        initialFocus={initialFocus}
        restoreFocus={restoreFocus}
        busy={form.busy}
        title={project ? t("projects:rename") : t("projects:create")}
        actions={
          <FormActions
            form={id}
            busy={form.busy}
            disabled={gone}
            label={project ? t("patterns:save") : t("projects:create")}
            close={requestClose}
          />
        }
      >
        <form
          id={id}
          ref={form.element}
          className={styles.dialogForm}
          {...form.composition}
          onSubmit={form.submit(async () => {
            if (gone) return;
            await save({
              name: name.trim(),
              writing_language:
                writingLanguage === "other"
                  ? customLanguage.trim()
                  : writingLanguage,
            });
          })}
        >
          <Field
            label={t("projects:name")}
            error={fields.name}
            control={(props) => (
              <input
                {...props}
                ref={initialFocus}
                required
                value={name}
                readOnly={form.busy || gone}
                onChange={(event) => setName(event.currentTarget.value)}
              />
            )}
          />
          {!project && (
            <Field
              label={t("projects:writingLanguage")}
              error={
                writingLanguage === "other"
                  ? undefined
                  : fields.writing_language
              }
              control={(props) => (
                <select
                  {...props}
                  value={writingLanguage}
                  aria-disabled={form.busy || undefined}
                  onChange={(event) => {
                    if (!form.busy)
                      setWritingLanguage(event.currentTarget.value);
                  }}
                >
                  {languages.map(({ code, label }) => (
                    <option key={code} value={code}>
                      {label}
                    </option>
                  ))}
                  <option value="other">{t("projects:languages.other")}</option>
                </select>
              )}
            />
          )}
          {!project && writingLanguage === "other" && (
            <Field
              label={t("projects:writingLanguageCode")}
              hint={t("projects:writingLanguageHint")}
              error={fields.writing_language}
              control={(props) => (
                <input
                  {...props}
                  required
                  value={customLanguage}
                  readOnly={form.busy}
                  onChange={(event) =>
                    setCustomLanguage(event.currentTarget.value)
                  }
                />
              )}
            />
          )}
          {form.error && Object.keys(fields).length === 0 && (
            <Notice tone="warning">{form.error.message}</Notice>
          )}
        </form>
      </Dialog>
      {discarding && (
        <ConfirmDialog
          open
          title={t("projects:discardTitle")}
          description={t("projects:discardDescription")}
          confirmLabel={t("projects:discard")}
          destructive
          onOpenChange={(open) => {
            if (!open) setDiscarding(false);
          }}
          onConfirm={() => {
            setDiscarding(false);
            close();
          }}
        />
      )}
    </>
  );
}

export function ProjectImportDialog({
  close,
  changed,
  restoreFocus,
  onImported,
}: {
  close: Close;
  changed: () => void;
  restoreFocus: () => HTMLElement | null;
  onImported: () => void;
}) {
  const { t, i18n } = useTranslation();
  const api = useApi();
  const [file, setFile] = useState<File>();
  const [name, setName] = useState("");
  const [result, setResult] = useState<{
    data: ImportResult;
    names: Map<string, string>;
    projectName?: string | undefined;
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
        onImported();
        changed();
        const labels = await bundleLabels(file);
        setResult({
          data,
          ...labels,
          projectName: name.trim() || labels.projectName,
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
      restoreFocus={restoreFocus}
      onOpenChange={(open) => {
        if (!open) close();
      }}
      busy={form.busy}
      title={
        result?.projectName
          ? t("projects:importedNamed", { name: result.projectName })
          : result
            ? t("projects:imported")
            : t("projects:import")
      }
      description={result ? undefined : t("projects:importDescription")}
      actions={
        result ? (
          <>
            <QuietAction onClick={close}>
              {t("projects:backToList")}
            </QuietAction>
            <PrimaryLink to={projectPath(result.data.project_id)}>
              {t("projects:openImported")}
            </PrimaryLink>
          </>
        ) : (
          <FormActions
            form={id}
            busy={form.busy}
            disabled={!file}
            label={t("projects:importAsNew")}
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
          ref={form.element}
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
                aria-disabled={form.busy || undefined}
                onClick={(event) => {
                  if (form.busy) event.preventDefault();
                }}
                onChange={(event) => {
                  if (!form.busy) setFile(event.currentTarget.files?.[0]);
                }}
              />
            )}
          />
          <Field
            label={t("projects:optionalName")}
            error={nameError}
            hint={t("projects:optionalNameHint")}
            control={(props) => (
              <input
                {...props}
                value={name}
                readOnly={form.busy}
                onChange={(event) => setName(event.currentTarget.value)}
              />
            )}
          />
          {form.error && !nameError && (
            <Notice tone="warning">
              {form.error.code === "validation_failed"
                ? t("projects:importInvalid")
                : form.error.code === "import.unsupported_version"
                  ? t("projects:importUpgrade")
                  : form.error.message}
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
  const reported = counts.filter(
    (entry): entry is readonly [string, number] => entry[1] !== undefined,
  );
  return (
    <>
      <div className={styles.importReceipt}>
        <Notice tone="success">
          {reported.length ? (
            <ul className={styles.importCounts} role="list">
              {reported.map(([label, count]) => (
                <li key={label}>
                  {t("projects:count", { label, number: number.format(count) })}
                </li>
              ))}
            </ul>
          ) : (
            t("projects:importComplete")
          )}
        </Notice>
      </div>
      <DroppedReferences references={data.dropped_references} names={names} />
    </>
  );
}
