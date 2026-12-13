import { useEffect, useId, useRef, useState } from "react";
import { useTranslation } from "react-i18next";
import { Link } from "react-router";
import { ApiError } from "../../api/errors";
import { PrimaryAction, PrimaryLink } from "../../shared/Actions";
import type { CardPickerSelection } from "../../shared/CardPicker";
import { Field } from "../../shared/Fields";
import { Notice } from "../../shared/Notice";
import { ErrorState } from "../../shared/RegionStates";
import { ProjectPage } from "../../shared/ScreenLayout";
import { useApi } from "../../shell/api-context";
import { useProject } from "../../shell/project-context";
import { checkBundle, exportAddress, isSessionError } from "./api";
import type { Destination, ExportOptions } from "./api";
import { CardSelection } from "./CardSelection";
import { CopyProject } from "./CopyProject";
import { NodeSelection } from "./NodeSelection";
import styles from "./TransferScreen.module.css";

type Check =
  | { state: "idle" | "working" }
  | { state: "ready"; exceeds: boolean }
  | { state: "error"; message: string };

function BundleDownload({
  projectId,
  options,
}: {
  projectId: string;
  options: ExportOptions;
}) {
  const { t } = useTranslation();
  const api = useApi();
  const request = useRef<AbortController | null>(null);
  const [check, setCheck] = useState<Check>({ state: "idle" });
  useEffect(() => () => request.current?.abort(), []);

  async function inspect() {
    if (request.current) return;
    const controller = new AbortController();
    request.current = controller;
    setCheck({ state: "working" });
    try {
      const exceeds = await checkBundle(
        api,
        projectId,
        options,
        controller.signal,
      );
      if (!controller.signal.aborted) setCheck({ state: "ready", exceeds });
    } catch (error) {
      if (controller.signal.aborted || isSessionError(error)) return;
      setCheck({
        state: "error",
        message:
          error instanceof ApiError ? error.message : t("errors:unexpected"),
      });
    } finally {
      request.current = null;
    }
  }

  return (
    <div className={styles.download}>
      {check.state === "working" && (
        <span role="status">{t("transfer:checking")}</span>
      )}
      {check.state === "error" && (
        <ErrorState
          heading="h3"
          message={check.message}
          retry={() => void inspect()}
        />
      )}
      {check.state === "ready" &&
        (check.exceeds ? (
          <Notice tone="warning">{t("transfer:tooLarge")}</Notice>
        ) : (
          <Notice>{t("transfer:ready")}</Notice>
        ))}
      <div className={styles.actions}>
        <PrimaryAction
          className={check.state === "ready" ? styles.secondary : undefined}
          aria-disabled={check.state === "working" || undefined}
          onClick={() => void inspect()}
        >
          {t("transfer:checkFile")}
        </PrimaryAction>
        {check.state === "ready" && (
          <PrimaryLink
            to={exportAddress(projectId, options)}
            reloadDocument
            download
          >
            {t("transfer:downloadBundle")}
          </PrimaryLink>
        )}
      </div>
    </div>
  );
}

export function TransferScreen() {
  const { t } = useTranslation();
  const { id, name } = useProject();
  return (
    <ProjectPage title={t("transfer:title")} layout="centered">
      <TransferContent key={id} projectId={id} projectName={name} />
    </ProjectPage>
  );
}

function TransferContent({
  projectId,
  projectName,
}: {
  projectId: string;
  projectName: string;
}) {
  const { t } = useTranslation();
  const selectionHint = useId();
  const [format, setFormat] = useState<ExportOptions["format"]>("bundle");
  const [scope, setScope] = useState<Destination["scope"]>("project");
  const [nodeId, setNodeId] = useState<string>();
  const [cards, setCards] = useState<CardPickerSelection[]>([]);
  const [history, setHistory] = useState(false);
  let destination: Destination | undefined;
  if (scope === "project") destination = { scope };
  if (scope === "node" && nodeId) destination = { scope, node_id: nodeId };
  if (scope === "entities" && cards.length) {
    destination = { scope, entity_id: cards.map(({ id }) => id) };
  }
  const options: ExportOptions | undefined = destination && {
    ...destination,
    format,
    history: format === "bundle" && history,
  };
  return (
    <div className={styles.columns}>
      <section className={styles.section} aria-labelledby="transfer-export">
        <h2 id="transfer-export">
          {t("transfer:export", { name: projectName })}
        </h2>
        <div className={styles.fields}>
          <Field
            label={t("transfer:format")}
            control={(props) => (
              <select
                {...props}
                value={format}
                onChange={(event) => {
                  const next = event.target.value;
                  if (next === "bundle" || next === "markdown") setFormat(next);
                }}
              >
                <option value="bundle">{t("transfer:bundle")}</option>
                <option value="markdown">{t("transfer:markdown")}</option>
              </select>
            )}
          />
          <Field
            label={t("transfer:scope")}
            control={(props) => (
              <select
                {...props}
                value={scope}
                onChange={(event) => {
                  const next = event.target.value;
                  if (
                    next === "project" ||
                    next === "node" ||
                    next === "entities"
                  )
                    setScope(next);
                }}
              >
                <option value="project">{t("transfer:wholeProject")}</option>
                <option value="node">{t("transfer:oneNode")}</option>
                <option value="entities">{t("transfer:chosenCards")}</option>
              </select>
            )}
          />
        </div>
        {scope === "node" && (
          <div className={styles.picker}>
            <NodeSelection
              projectId={projectId}
              selectedId={nodeId}
              onSelect={setNodeId}
            />
          </div>
        )}
        {scope === "entities" && (
          <CardSelection
            projectId={projectId}
            selected={cards}
            onSelectionChange={setCards}
          />
        )}
        {format === "bundle" && (
          <label className={styles.choice}>
            <input
              type="checkbox"
              checked={history}
              onChange={(event) => setHistory(event.target.checked)}
            />
            {t("transfer:history")}
          </label>
        )}
        <div className={styles.exclusions}>
          <Notice>{t("transfer:exclusions")}</Notice>
        </div>
        {!options ? (
          <div className={styles.download}>
            <p id={selectionHint}>
              {scope === "entities"
                ? t("transfer:chooseCards")
                : t("transfer:chooseNode")}
            </p>
            <div className={styles.actions}>
              <button type="button" disabled aria-describedby={selectionHint}>
                {format === "bundle"
                  ? t("transfer:downloadBundle")
                  : t("transfer:downloadMarkdown")}
              </button>
            </div>
          </div>
        ) : format === "bundle" ? (
          <BundleDownload
            key={exportAddress(projectId, options)}
            projectId={projectId}
            options={options}
          />
        ) : (
          <div className={styles.actions}>
            <PrimaryLink
              to={exportAddress(projectId, options)}
              reloadDocument
              download
            >
              {t("transfer:downloadMarkdown")}
            </PrimaryLink>
          </div>
        )}
      </section>
      <section className={styles.section} aria-labelledby="transfer-import">
        <h2 id="transfer-import">{t("transfer:import")}</h2>
        <div className={styles.importInstructions}>
          <h3>{t("transfer:bundle")}</h3>
          <p>{t("transfer:projectImportHelp")}</p>
          <Link className={styles.secondaryLink} to="/projects">
            {t("transfer:projectImport")}
          </Link>
        </div>
        <div className={styles.importInstructions}>
          <h3>{t("transfer:existingOutline")}</h3>
          <p>{t("transfer:outlineImportHelp")}</p>
          <Link
            className={styles.secondaryLink}
            to={`/p/${encodeURIComponent(projectId)}`}
          >
            {t("transfer:outlineImport")}
          </Link>
        </div>
        <CopyProject projectId={projectId} projectName={projectName} />
      </section>
    </div>
  );
}
