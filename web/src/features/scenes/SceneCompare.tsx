import { useQuery } from "@tanstack/react-query";
import { useState } from "react";
import { useTranslation } from "react-i18next";
import { PrimaryAction, QuietAction } from "../../shared/Actions";
import { Field } from "../../shared/Fields";
import { Notice } from "../../shared/Notice";
import {
  EmptyState,
  ErrorState,
  LoadingState,
} from "../../shared/RegionStates";
import { useApi } from "../../shell/api-context";
import { useProject } from "../../shell/project-context";
import { loadVersion } from "./draft-data";
import type { SceneVersion } from "./draft-data";
import { isSceneEdit, readSceneRun } from "./run-data";
import type { SceneEdit, SceneRun } from "./run-data";
import { sceneKeys } from "./keys";
import type { Scene } from "./scene-data";
import { SceneRunCost } from "./SceneRunPreview";
import { ChosenMark } from "./VersionHistory";
import styles from "./SceneRuns.module.css";

type CompareActions = {
  choose: (version: SceneVersion) => void;
  replace: (version: SceneVersion) => void;
  clear: () => void;
  take: (version: SceneVersion, paragraph: string) => Promise<boolean>;
  startEdit?: (edit: SceneEdit) => void;
};

export function SceneCompare({
  scene,
  versions,
  mixing,
  live,
  acceptedEdit,
  destination,
  ...actions
}: CompareActions & {
  scene: Scene;
  versions: SceneVersion[];
  mixing: boolean;
  live?: SceneRun;
  acceptedEdit?: { runId: string; base: SceneEdit };
  destination: string;
}) {
  const { t } = useTranslation();
  const project = useProject();
  const [left, setLeft] = useState<string>();
  const [right, setRight] = useState<string>();
  const [active, setActive] = useState<"left" | "right">("left");
  const liveBaseId = live?.input.base_version_id;
  const draftBase =
    live?.id &&
    live.id === acceptedEdit?.runId &&
    "draft_revision" in acceptedEdit.base.reference
      ? acceptedEdit.base
      : undefined;
  const first = live
    ? (versions.find(({ id }) => id === liveBaseId) ??
      versions.find(({ run_id }) => run_id === live.id))
    : (versions.find(({ id }) => id === left) ??
      versions.find(
        ({ run_id }) => acceptedEdit && run_id === acceptedEdit.runId,
      ) ??
      versions[0]);
  const second = live
    ? undefined
    : (versions.find(({ id }) => id === right && id !== first?.id) ??
      versions.find(({ id }) => id === first?.parent_ids[0]) ??
      versions.find(({ id }) => id !== first?.id));
  const hasFirst = Boolean(first || draftBase);
  if (!first && !live)
    return (
      <EmptyState
        title={t("scenes:noVersions")}
        description={t("scenes:noVersionsHelp")}
        heading="h2"
      />
    );
  return (
    <section
      className={styles.comparison}
      data-mixing={mixing || undefined}
      aria-label={t("scenes:runCompare")}
    >
      {hasFirst && (second || live) && (
        <div className={styles.compareSwitch}>
          <QuietAction
            aria-pressed={active === "left"}
            onClick={() => setActive("left")}
          >
            {first
              ? t("scenes:versionNumber", { number: first.version_number })
              : draftBase?.title}
          </QuietAction>
          <QuietAction
            aria-pressed={active === "right"}
            onClick={() => setActive("right")}
          >
            {second
              ? t("scenes:versionNumber", { number: second.version_number })
              : t("scenes:runArriving")}
          </QuietAction>
        </div>
      )}
      <div
        className={styles.pages}
        data-single={(!second && (!live || !hasFirst)) || undefined}
      >
        {!first && draftBase && (
          <div className={styles.side} data-current={active === "left"}>
            <article className={styles.versionPage}>
              <header>
                <h3>{t("scenes:editBase", { title: draftBase.title })}</h3>
              </header>
              <div
                className={styles.reading}
                role="region"
                aria-label={draftBase.title}
                tabIndex={0}
                lang={project.writing_language}
              >
                {draftBase.text}
              </div>
            </article>
          </div>
        )}
        {(
          [
            { side: "left", version: first, select: setLeft },
            { side: "right", version: second, select: setRight },
          ] as const
        ).map(
          ({ side, version, select }) =>
            version && (
              <div
                key={side}
                className={styles.side}
                data-current={side === active || (!second && !live)}
              >
                <Field
                  label={t("scenes:runCompareVersion")}
                  control={(props) => (
                    <select
                      {...props}
                      disabled={Boolean(live)}
                      value={version.id}
                      onChange={(event) => select(event.currentTarget.value)}
                    >
                      {versions
                        .filter(
                          ({ id }) =>
                            id !== (side === "left" ? second?.id : first?.id),
                        )
                        .map((row) => (
                          <option key={row.id} value={row.id}>
                            {t("scenes:versionNumber", {
                              number: row.version_number,
                            })}
                            {row.title ? ` · ${row.title}` : ""}
                          </option>
                        ))}
                    </select>
                  )}
                />
                <ReadingPage
                  key={version.id}
                  scene={scene}
                  version={version}
                  parent={versions.find(
                    ({ id }) => id === version.parent_ids[0],
                  )}
                  destination={destination}
                  {...actions}
                  showBase={(id) => {
                    if (side === "left") setRight(id);
                    else setLeft(id);
                    setActive(side === "left" ? "right" : "left");
                  }}
                  take={(source, paragraph) => {
                    setActive(side);
                    return actions.take(source, paragraph);
                  }}
                />
              </div>
            ),
        )}
        {live && (
          <div
            className={styles.side}
            data-current={!hasFirst || active === "right"}
          >
            <article className={styles.versionPage} data-origin="generated">
              <header>
                <h3>{t("scenes:runArriving")}</h3>
                <p className={styles.versionMeta}>
                  <SceneRunCost {...live} active />
                </p>
              </header>
              <div
                className={styles.reading}
                role="region"
                aria-label={t("scenes:runArriving")}
                tabIndex={0}
              >
                {live.writing?.text ? (
                  <div lang={project.writing_language}>{live.writing.text}</div>
                ) : (
                  <p>{t("scenes:runThinking")}</p>
                )}
              </div>
              <footer className={styles.versionFoot}>
                {live.writing
                  ? t("scenes:runProgress", live.writing)
                  : t("scenes:runWaitingForFirst")}
              </footer>
            </article>
          </div>
        )}
      </div>
    </section>
  );
}

function ReadingPage({
  scene,
  version,
  parent,
  choose,
  replace,
  clear,
  take,
  startEdit,
  showBase,
  destination,
}: CompareActions & {
  scene: Scene;
  version: SceneVersion;
  parent?: SceneVersion;
  destination: string;
  showBase: (id: string) => void;
}) {
  const { t } = useTranslation();
  const api = useApi();
  const project = useProject();
  const [inserted, setInserted] = useState<number>();
  const [taking, setTaking] = useState<number>();
  const data = useQuery({
    queryKey: sceneKeys.version(project.id, scene.id, version.id),
    queryFn: ({ signal }) =>
      loadVersion(api, project.id, scene.id, version.id, signal),
  });
  const parentId = version.parent_ids[0];
  const run = useQuery({
    queryKey: sceneKeys.run(project.id, scene.id, version.run_id ?? ""),
    enabled: Boolean(version.run_id && parentId),
    queryFn: ({ signal }) =>
      readSceneRun(api, project.id, version.run_id!, signal),
  });
  const tool = run.data?.tool;
  const revised = tool === "scene_revise";
  const base = useQuery({
    queryKey: sceneKeys.version(project.id, scene.id, parentId ?? ""),
    enabled: Boolean(tool && isSceneEdit(tool) && parent),
    queryFn: ({ signal }) =>
      loadVersion(api, project.id, scene.id, parentId!, signal),
  });
  const chosen = version.id === scene.chosen_version_id;
  const number = t("scenes:versionNumber", { number: version.version_number });
  const title = version.title
    ? t("scenes:numberAndTitle", { number, title: version.title })
    : number;
  const paragraphs = data.data?.content.text.split("\n") ?? [];
  const [focusedParagraph, setFocusedParagraph] = useState<number>();
  const tabbable =
    focusedParagraph ?? paragraphs.findIndex((paragraph) => paragraph.trim());
  const remarks = data.data?.content.remarks;
  const original = parent && !base.error ? base.data?.content : undefined;
  const originalParagraphs =
    revised && original ? new Set(original.text.split("\n")) : undefined;
  const baseNumber =
    parent && t("scenes:versionNumber", { number: parent.version_number });
  const parentTitle = parent?.title
    ? t("scenes:numberAndTitle", { number: baseNumber, title: parent.title })
    : baseNumber;
  const baseTitle = tool && isSceneEdit(tool) ? parentTitle : undefined;
  const cutRevision = revised && Boolean(version.stop);
  return (
    <article className={styles.versionPage} data-origin={version.origin}>
      <header>
        <h3 lang={project.writing_language}>{title}</h3>
        {chosen && <ChosenMark>{t("scenes:chosen")}</ChosenMark>}
        <p className={styles.versionMeta}>
          {version.origin === "generated"
            ? t("scenes:runGeneratedOrigin")
            : t(`common:codes.Origin.${version.origin}`)}
          {" · "}
          {t("scenes:chosenLength", { count: version.char_count })}
          {" · "}
          {version.origin === "generated" ? (
            <SceneRunCost {...version} />
          ) : (
            t("scenes:runNoModel")
          )}
        </p>
        {version.stop && (
          <Notice tone="warning">
            {t("scenes:unfinished")} · {t(`common:codes.Stop.${version.stop}`)}
          </Notice>
        )}
        {baseTitle && parentId && (
          <QuietAction onClick={() => showBase(parentId)}>
            {t("scenes:editBase", { title: baseTitle })}
          </QuietAction>
        )}
        {remarks && (
          <details
            className={styles.remarks}
            open={Boolean(tool && isSceneEdit(tool)) || !remarks.includes("\n")}
          >
            <summary>{t("scenes:runRemarks")}</summary>
            <p lang={project.writing_language}>{remarks}</p>
          </details>
        )}
      </header>
      <div
        className={styles.reading}
        role="region"
        tabIndex={0}
        aria-label={title}
        onKeyDown={(event) => {
          if (
            !(event.target instanceof HTMLButtonElement) ||
            !["ArrowDown", "ArrowUp"].includes(event.key) ||
            event.nativeEvent.isComposing
          )
            return;
          const buttons = Array.from(
            event.currentTarget.querySelectorAll<HTMLButtonElement>("button"),
          );
          const index = buttons.indexOf(event.target);
          const next = buttons[index + (event.key === "ArrowDown" ? 1 : -1)];
          if (next) {
            event.preventDefault();
            next.focus();
          }
        }}
      >
        {data.error && (
          <ErrorState
            heading="h3"
            message={data.error.message}
            retry={() => void data.refetch()}
          />
        )}
        {data.isPending && <LoadingState />}
        {paragraphs.map((paragraph, index) => (
          <div key={index} className={styles.paragraph}>
            {paragraph.trim() && (
              <QuietAction
                className={styles.takeButton}
                disabled={taking !== undefined}
                tabIndex={tabbable === index ? 0 : -1}
                onFocus={() => setFocusedParagraph(index)}
                aria-label={t("scenes:runTakeNamed", {
                  version: number,
                  paragraph: index + 1,
                })}
                onClick={async (event) => {
                  const button = event.currentTarget;
                  setTaking(index);
                  try {
                    if (await take(version, paragraph)) setInserted(index);
                  } finally {
                    setTaking(undefined);
                    requestAnimationFrame(() =>
                      button.focus({ preventScroll: true }),
                    );
                  }
                }}
              >
                {inserted === index ? "✓" : "+"}
              </QuietAction>
            )}
            <div>
              {originalParagraphs && paragraph.trim() && (
                <span
                  className={styles.paragraphStatus}
                  data-unchanged={originalParagraphs.has(paragraph)}
                >
                  {t(
                    originalParagraphs.has(paragraph)
                      ? "scenes:editUnchanged"
                      : "scenes:editChanged",
                  )}
                </span>
              )}
              <p lang={project.writing_language}>{paragraph || "\u00a0"}</p>
            </div>
          </div>
        ))}
      </div>
      <footer className={styles.versionFoot}>
        {startEdit &&
          data.data?.content.text.trim() &&
          (!version.run_id || !parentId || run.isSuccess) && (
            <div className={styles.editActions}>
              {cutRevision
                ? original &&
                  baseTitle &&
                  parentId && (
                    <QuietAction
                      onClick={() =>
                        startEdit({
                          tool: "scene_revise",
                          title: baseTitle,
                          text: original.text,
                          reference: { base_version_id: parentId },
                        })
                      }
                    >
                      {t("scenes:reviseOriginal")}
                    </QuietAction>
                  )
                : (["scene_revise", "scene_continue"] as const).map(
                    (editTool) => (
                      <QuietAction
                        key={editTool}
                        onClick={() =>
                          startEdit({
                            tool: editTool,
                            title,
                            text: data.data.content.text,
                            reference: { base_version_id: version.id },
                          })
                        }
                      >
                        {t(
                          editTool === "scene_revise"
                            ? "scenes:reviseText"
                            : "scenes:continueText",
                        )}
                      </QuietAction>
                    ),
                  )}
            </div>
          )}
        <span>{t("scenes:runTakeDestination", { destination })}</span>
        {inserted !== undefined && (
          <span role="status">{t("scenes:runParagraphTaken")}</span>
        )}
        <QuietAction onClick={() => replace(version)}>
          {t("scenes:replaceDraft")}
        </QuietAction>
        <PrimaryAction onClick={() => (chosen ? clear() : choose(version))}>
          {chosen ? t("scenes:clearChoice") : t("scenes:chooseVersion")}
        </PrimaryAction>
      </footer>
    </article>
  );
}
