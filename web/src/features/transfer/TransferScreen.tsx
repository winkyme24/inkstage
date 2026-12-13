import { useEffect, useId, useRef, useState } from "react";
import { useTranslation } from "react-i18next";
import { Link } from "react-router";
import { ApiError } from "../../api/errors";
import type { CardPickerSelection } from "../../shared/CardPicker";
import { FormSection } from "../../shared/Fields";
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
      <button
        type="button"
        aria-disabled={check.state === "working" || undefined}
        onClick={() => void inspect()}
      >
        {t("transfer:checkFile")}
      </button>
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
      {check.state === "ready" && (
        <>
          {check.exceeds ? (
            <Notice tone="warning">{t("transfer:tooLarge")}</Notice>
          ) : (
            <Notice>{t("transfer:ready")}</Notice>
          )}
          <a
            className={styles.primaryLink}
            href={exportAddress(projectId, options)}
            download
          >
            {t("transfer:downloadBundle")}
          </a>
        </>
      )}
    </div>
  );
}

export function TransferScreen() {
  const { t } = useTranslation();
  const { id, name } = useProject();
  return (
    <ProjectPage title={t("transfer:title")}>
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
  const radioName = useId();
  const scopeName = useId();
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
  const address = options && exportAddress(projectId, options);
  return (
    <div className={styles.columns}>
      <section className={styles.section} aria-labelledby="transfer-export">
        <h2 id="transfer-export">{t("transfer:export")}</h2>
        <FormSection title={t("transfer:format")}>
          <label className={styles.choice}>
            <input
              type="radio"
              name={radioName}
              checked={format === "bundle"}
              onChange={() => setFormat("bundle")}
            />
            {t("transfer:bundle")}
          </label>
          <label className={styles.choice}>
            <input
              type="radio"
              name={radioName}
              checked={format === "markdown"}
              onChange={() => setFormat("markdown")}
            />
            {t("transfer:markdown")}
          </label>
        </FormSection>
        <FormSection title={t("transfer:scope")}>
          <label className={styles.choice}>
            <input
              type="radio"
              name={scopeName}
              checked={scope === "project"}
              onChange={() => setScope("project")}
            />
            {t("transfer:wholeProject")}
          </label>
          <label className={styles.choice}>
            <input
              type="radio"
              name={scopeName}
              checked={scope === "node"}
              onChange={() => setScope("node")}
            />
            {t("transfer:oneNode")}
          </label>
          <label className={styles.choice}>
            <input
              type="radio"
              name={scopeName}
              checked={scope === "entities"}
              onChange={() => setScope("entities")}
            />
            {t("transfer:chosenCards")}
          </label>
        </FormSection>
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
        <p>{t("transfer:exclusions")}</p>
        {!options ? (
          <div className={styles.download}>
            <button type="button" disabled aria-describedby={selectionHint}>
              {format === "bundle"
                ? t("transfer:downloadBundle")
                : t("transfer:downloadMarkdown")}
            </button>
            <p id={selectionHint}>
              {scope === "entities"
                ? t("transfer:chooseCards")
                : t("transfer:chooseNode")}
            </p>
          </div>
        ) : format === "bundle" ? (
          <BundleDownload
            key={address}
            projectId={projectId}
            options={options}
          />
        ) : (
          <a className={styles.primaryLink} href={address} download>
            {t("transfer:downloadMarkdown")}
          </a>
        )}
      </section>
      <section className={styles.section} aria-labelledby="transfer-import">
        <h2 id="transfer-import">{t("transfer:import")}</h2>
        <div>
          <h3>
            <Link to="/projects">{t("transfer:projectImport")}</Link>
          </h3>
          <p>{t("transfer:projectImportHelp")}</p>
        </div>
        <div>
          <h3>
            <Link to={`/p/${encodeURIComponent(projectId)}`}>
              {t("transfer:outlineImport")}
            </Link>
          </h3>
          <p>{t("transfer:outlineImportHelp")}</p>
        </div>
        <CopyProject projectId={projectId} projectName={projectName} />
      </section>
    </div>
  );
}
