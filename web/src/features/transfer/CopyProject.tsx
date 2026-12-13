import { useEffect, useState } from "react";
import { useQueryClient } from "@tanstack/react-query";
import { useTranslation } from "react-i18next";
import { Link } from "react-router";
import { ApiError, fieldErrors } from "../../api/errors";
import { keys } from "../../api/keys";
import type { components } from "../../api/schema";
import { PrimaryLink } from "../../shared/Actions";
import { ConfirmDialog } from "../../shared/Dialog";
import { Field } from "../../shared/Fields";
import { Notice } from "../../shared/Notice";
import { useApi } from "../../shell/api-context";
import {
  copyProject,
  CopyExceedsImportLimit,
  CopyOutcomeUnknown,
  isSessionError,
} from "./api";
import styles from "./TransferScreen.module.css";

export function CopyProject({
  projectId,
  projectName,
}: {
  projectId: string;
  projectName: string;
}) {
  const { t, i18n } = useTranslation();
  const api = useApi();
  const cache = useQueryClient();
  const [open, setOpen] = useState(false);
  const [name, setName] = useState("");
  const [error, setError] = useState<string>();
  const [nameError, setNameError] = useState<string>();
  const [unknown, setUnknown] = useState(false);
  const [copying, setCopying] = useState(false);
  const [result, setResult] = useState<
    components["schemas"]["ImportResult"] & { name: string }
  >();

  useEffect(() => {
    if (!open || !name) return;
    function protectName(event: Event) {
      event.preventDefault();
    }
    window.addEventListener("inkstage:before-asset-reload", protectName);
    return () =>
      window.removeEventListener("inkstage:before-asset-reload", protectName);
  }, [open, name]);

  useEffect(() => {
    if (!copying) return;
    function protectCopy(event: BeforeUnloadEvent) {
      event.preventDefault();
      event.returnValue = "";
    }
    window.addEventListener("beforeunload", protectCopy);
    return () => window.removeEventListener("beforeunload", protectCopy);
  }, [copying]);

  function changeOpen(next: boolean) {
    setOpen(next);
    if (next) {
      setName("");
      setNameError(undefined);
      setError(undefined);
      setUnknown(false);
    }
  }

  async function confirm() {
    if (unknown) return false as const;
    const title = name.trim();
    if (!title || Array.from(title).length > 200) {
      setNameError(t("transfer:copyNameLength"));
      return false as const;
    }
    if (title === projectName.trim()) {
      setNameError(t("transfer:copyNameDifferent"));
      return false as const;
    }
    setError(undefined);
    setNameError(undefined);
    setCopying(true);
    try {
      const copied = await copyProject(api, projectId, title);
      setResult({ ...copied, name: title });
      setOpen(false);
      void cache.invalidateQueries({ queryKey: keys.projects });
    } catch (failure) {
      if (isSessionError(failure)) return false as const;
      if (failure instanceof CopyOutcomeUnknown) {
        setUnknown(true);
        setError(t("transfer:copyUnknown"));
        void cache.invalidateQueries({ queryKey: keys.projects });
      } else if (failure instanceof CopyExceedsImportLimit) {
        setError(t("transfer:copyTooLarge"));
      } else if (failure instanceof ApiError) {
        const fields = fieldErrors(failure, i18n, ["query.name", "name"]);
        const invalidName = fields["query.name"] ?? fields.name;
        if (invalidName) setNameError(invalidName);
        else setError(t("transfer:copyFailed", { reason: failure.message }));
      } else {
        setError(t("transfer:copyFailed", { reason: t("errors:unexpected") }));
      }
      return false as const;
    } finally {
      setCopying(false);
    }
  }

  return (
    <div className={styles.copy}>
      <ConfirmDialog
        title={t("transfer:copyTitle")}
        description={t("transfer:copyDescription")}
        trigger={<button type="button">{t("transfer:copyTitle")}</button>}
        open={open}
        onOpenChange={changeOpen}
        confirmLabel={t("transfer:copyConfirm")}
        confirmDisabled={unknown}
        onConfirm={confirm}
      >
        <p>{t("transfer:copyExclusions")}</p>
        <Field
          label={t("transfer:copyName")}
          error={nameError}
          control={(props) => (
            <input
              {...props}
              value={name}
              disabled={copying}
              onChange={(event) => {
                setName(event.target.value);
                setNameError(undefined);
              }}
            />
          )}
        />
        {copying && <p role="status">{t("transfer:copying")}</p>}
        {error && (
          <Notice
            tone="warning"
            action={
              unknown && (
                <Link to="/projects">{t("transfer:viewProjects")}</Link>
              )
            }
          >
            {error}
          </Notice>
        )}
      </ConfirmDialog>
      {result && (
        <div className={styles.copyReceipt}>
          <Notice
            tone="success"
            action={
              <PrimaryLink to={`/p/${encodeURIComponent(result.project_id)}`}>
                {t("transfer:openCopy")}
              </PrimaryLink>
            }
          >
            {t("transfer:copyCreated", { name: result.name })}
          </Notice>
          {!!result.dropped_references.length && (
            <Notice tone="warning">
              {t("transfer:copyMissing", {
                count: result.dropped_references.length,
              })}
              <ul>
                {result.dropped_references.map(
                  ({ field, record, target }, index) => (
                    <li key={JSON.stringify([field, record, target, index])}>
                      {t("transfer:missingReference", {
                        field,
                        id: target.slice(0, 8),
                      })}
                    </li>
                  ),
                )}
              </ul>
            </Notice>
          )}
        </div>
      )}
    </div>
  );
}
