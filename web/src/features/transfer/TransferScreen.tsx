import { useQuery } from "@tanstack/react-query";
import { useEffect, useId, useRef, useState } from "react";
import { useTranslation } from "react-i18next";
import { Link } from "react-router";
import { ApiError } from "../../api/errors";
import { PrimaryAction } from "../../shared/Actions";
import type { CardPickerSelection } from "../../shared/CardPicker";
import { Field } from "../../shared/Fields";
import { Notice } from "../../shared/Notice";
import { ErrorState } from "../../shared/RegionStates";
import { ProjectPage } from "../../shared/ScreenLayout";
import { useApi } from "../../shell/api-context";
import { useProject } from "../../shell/project-context";
import { useSignedInUser } from "../../shell/user-context";
import { inspectExport, exportAddress, isSessionError } from "./api";
import type { Destination, ExportOptions } from "./api";
import { CardSelection } from "./CardSelection";
import { CopyProject } from "./CopyProject";
import { NodeSelection } from "./NodeSelection";
import styles from "./TransferScreen.module.css";

type Check =
  | { state: "idle" | "working" | "sent" }
  | { state: "oversized"; limits: string[] }
  | { state: "error"; message: string };

function limitLabel(field: string, t: ReturnType<typeof useTranslation>["t"]) {
  switch (field) {
    case "bytes":
      return t("transfer:limitBytes");
    case "rules":
      return t("transfer:limitRules");
    case "entities":
      return t("transfer:limitCards");
    case "entity_revisions":
      return t("transfer:limitHistory");
    case "outline_nodes":
      return t("transfer:limitNodes");
    case "ideas":
      return t("transfer:limitIdeas");
    default:
      return t("transfer:limitOther");
  }
}

function Download({
  projectId,
  options,
}: {
  projectId: string;
  options: ExportOptions;
}) {
  const { t } = useTranslation();
  const api = useApi();
  const request = useRef<AbortController | null>(null);
  const download = useRef<HTMLAnchorElement>(null);
  const [check, setCheck] = useState<Check>({ state: "idle" });
  useEffect(() => () => request.current?.abort(), []);

  async function inspect(allowOversized = false) {
    if (request.current) return;
    const controller = new AbortController();
    request.current = controller;
    setCheck({ state: "working" });
    try {
      const limits = await inspectExport(
        api,
        projectId,
        options,
        controller.signal,
      );
      if (controller.signal.aborted) return;
      if (limits.length && !allowOversized) {
        setCheck({ state: "oversized", limits });
        return;
      }
      download.current?.click();
      setCheck({ state: "sent" });
    } catch (error) {
      if (controller.signal.aborted || isSessionError(error)) return;
      const unavailable = error instanceof ApiError && error.status === 404;
      const message =
        unavailable && options.scope === "node"
          ? t("transfer:nodeUnavailable")
          : unavailable && options.scope === "entities"
            ? t("transfer:cardsUnavailable")
            : error instanceof ApiError
              ? error.message
              : t("errors:unexpected");
      setCheck({ state: "error", message });
    } finally {
      request.current = null;
    }
  }

  return (
    <div className={styles.download}>
      <a
        ref={download}
        href={exportAddress(projectId, options)}
        download
        hidden
      />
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
      {check.state === "oversized" && (
        <Notice tone="warning">
          {t("transfer:tooLarge")}
          <ul>
            {[
              ...new Set(check.limits.map((field) => limitLabel(field, t))),
            ].map((limit) => (
              <li key={limit}>{limit}</li>
            ))}
          </ul>
        </Notice>
      )}
      {check.state === "sent" && (
        <p role="status">{t("transfer:downloadRequested")}</p>
      )}
      <div className={styles.actions}>
        <PrimaryAction
          aria-disabled={check.state === "working" || undefined}
          onClick={() => void inspect(check.state === "oversized")}
        >
          {check.state === "oversized"
            ? t("transfer:downloadAnyway")
            : options.format === "bundle"
              ? t("transfer:downloadBundle")
              : t("transfer:downloadMarkdown")}
        </PrimaryAction>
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
  const api = useApi();
  const { id: userId } = useSignedInUser();
  const { data: extensions, isError } = useQuery({
    queryKey: ["installed-extensions", userId],
    queryFn: async ({ signal }) =>
      (await api.GET("/api/extensions", { signal, cache: "no-store" })).data,
    retry: false,
  });
  const storesProjectData =
    !isError &&
    Array.isArray(extensions) &&
    extensions.some(
      (entry) =>
        entry &&
        typeof entry === "object" &&
        "stores_project_data" in entry &&
        entry.stores_project_data === true,
    );
  const selectionHint = useId();
  const exportNotice = useId();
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
                aria-describedby={exportNotice}
                value={format}
                onChange={(event) => {
                  const next = event.target.value;
                  if (next === "bundle" || next === "markdown") setFormat(next);
                }}
              >
                <option value="bundle">{t("transfer:bundleFormat")}</option>
                <option value="markdown">{t("transfer:markdownFormat")}</option>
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
        <div className={styles.exclusions} id={exportNotice}>
          <Notice>
            {format === "markdown"
              ? t("transfer:markdownIncludesHidden")
              : t("transfer:exclusions")}
          </Notice>
          {storesProjectData && <p>{t("transfer:extensionExport")}</p>}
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
        ) : (
          <Download
            key={exportAddress(projectId, options)}
            projectId={projectId}
            options={options}
          />
        )}
      </section>
      <section className={styles.section} aria-labelledby="transfer-import">
        <h2 id="transfer-import">{t("transfer:import")}</h2>
        <div className={styles.importInstructions}>
          <h3>{t("transfer:bundle")}</h3>
          <p>{t("transfer:projectImportHelp")}</p>
          {format === "markdown" && <p>{t("transfer:markdownExclusions")}</p>}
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
