import { useQuery } from "@tanstack/react-query";
import { useId, useMemo, useRef, useState } from "react";
import type { TFunction } from "i18next";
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
import type { SceneVersion, WritingFormat } from "./draft-data";
import { isSceneEdit, readSceneRun, runBaseVersion } from "./run-data";
import type { SceneEdit, SceneRun } from "./run-data";
import { sceneKeys } from "./keys";
import { compareRevisionParagraphs } from "./revision-paragraphs";
import type { RevisionChanges, RevisionMarker } from "./revision-paragraphs";
import type { Scene } from "./scene-data";
import { SceneRunCost } from "./SceneRunPreview";
import { ChosenMark } from "./VersionHistory";
import styles from "./SceneRuns.module.css";

type CompareActions = {
  choose: (version: SceneVersion) => void;
  replace: (version: SceneVersion) => void;
  review?: (version: string) => void;
  clear: () => void;
  take: (version: SceneVersion, paragraph: string) => Promise<boolean>;
  startEdit?: (edit: SceneEdit) => void;
};
type ReadingRole = "base" | "revise" | "continue";
type Side = "left" | "right";
type ChangeKind = "rewritten" | "added" | "removed";

function markerLabel(t: TFunction, mark: RevisionMarker) {
  switch (mark) {
    case "unchanged":
      return t("scenes:editUnchanged");
    case "rewritten":
      return t("scenes:editChanged");
    case "possible":
      return t("scenes:editPossibleRewrite");
    case "whitespace":
      return t("scenes:editWhitespace");
    case "added":
      return t("scenes:editAdded");
  }
}

function useVersionText(scene: Scene, id?: string) {
  const api = useApi();
  const project = useProject();
  return useQuery({
    queryKey: sceneKeys.version(project.id, scene.id, id ?? ""),
    enabled: Boolean(id),
    queryFn: ({ signal }) =>
      loadVersion(api, project.id, scene.id, id!, signal),
  });
}

export function SceneCompare({
  scene,
  format,
  versions,
  mixing,
  live,
  destination,
  ...actions
}: CompareActions & {
  scene: Scene;
  format?: WritingFormat;
  versions: SceneVersion[];
  mixing: boolean;
  live?: SceneRun;
  destination: string;
}) {
  const { t } = useTranslation();
  const api = useApi();
  const project = useProject();
  const [left, setLeft] = useState<string>();
  const [right, setRight] = useState<string>();
  const [active, setActive] = useState<Side>();
  const paragraphList = useId();
  const latest = versions[0];
  const selectedLeft = versions.find(({ id }) => id === left);
  const selectedRight = versions.find(({ id }) => id === right);
  const candidate = selectedRight ?? latest;
  const candidateParent = versions.find(
    ({ id }) => id === candidate?.parent_ids[0],
  );
  const candidateRun = useQuery({
    queryKey: sceneKeys.run(project.id, scene.id, candidate?.run_id ?? ""),
    enabled: Boolean(!live && candidate?.run_id && candidateParent),
    queryFn: ({ signal }) =>
      readSceneRun(api, project.id, candidate!.run_id!, signal),
  });
  const tool = live?.tool ?? candidateRun.data?.tool;
  const paired =
    !live &&
    candidateParent &&
    tool &&
    isSceneEdit(tool) &&
    (!selectedLeft || selectedLeft.id === candidateParent.id);
  const resultRole = tool === "scene_revise" ? "revise" : "continue";
  const revisedPair = Boolean(paired && resultRole === "revise");
  const sourceText = useVersionText(
    scene,
    revisedPair ? candidateParent?.id : undefined,
  );
  const resultText = useVersionText(
    scene,
    revisedPair ? candidate?.id : undefined,
  );
  const changes = useMemo(
    () =>
      revisedPair && sourceText.data && resultText.data
        ? compareRevisionParagraphs(
            sourceText.data.content.text,
            resultText.data.content.text,
          )
        : undefined,
    [revisedPair, sourceText.data, resultText.data],
  );
  const liveEdit = Boolean(live && tool && isSceneEdit(tool));
  const visibleSide = active ?? (paired || liveEdit ? "right" : "left");
  function versionLabel(version: SceneVersion, role?: ReadingRole) {
    const title = t("scenes:versionNumber", { number: version.version_number });
    if (role === "base") return t("scenes:compareBase", { title });
    if (role === "revise") return t("scenes:compareRevision", { title });
    if (role === "continue") return t("scenes:compareContinuation", { title });
    return title;
  }
  const liveBaseId = live && runBaseVersion(live);
  const first = live
    ? liveEdit
      ? versions.find(({ id }) => id === liveBaseId)
      : versions.find(({ run_id }) => run_id === live.id)
    : paired
      ? candidateParent
      : (selectedLeft ?? latest);
  const second = live
    ? undefined
    : paired
      ? candidate
      : (versions.find(({ id }) => id === right && id !== first?.id) ??
        versions.find(({ id }) => id === first?.parent_ids[0]) ??
        versions.find(({ id }) => id !== first?.id));
  const hasFirst = Boolean(first);
  function paragraphId(side: Side, index: number) {
    return `${paragraphList}-${side}-${index}`;
  }
  function jumpTo(kind: ChangeKind, index: number) {
    const side = kind === "removed" ? "left" : "right";
    setActive(side);
    requestAnimationFrame(() =>
      document.getElementById(paragraphId(side, index))?.focus(),
    );
  }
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
            aria-pressed={visibleSide === "left"}
            onClick={() => setActive("left")}
          >
            {first &&
              versionLabel(first, paired || liveEdit ? "base" : undefined)}
          </QuietAction>
          <QuietAction
            aria-pressed={visibleSide === "right"}
            onClick={() => setActive("right")}
          >
            {second
              ? versionLabel(second, paired ? resultRole : undefined)
              : t("scenes:runArriving")}
          </QuietAction>
        </div>
      )}
      <div
        className={styles.pages}
        data-single={(!second && (!live || !hasFirst)) || undefined}
      >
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
                data-current={side === visibleSide || (!second && !live)}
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
                  format={format}
                  version={version}
                  changes={changes}
                  paragraphId={(index) => paragraphId(side, index)}
                  jumpTo={jumpTo}
                  role={
                    side === "left" && (paired || liveEdit)
                      ? "base"
                      : side === "right" && paired
                        ? resultRole
                        : undefined
                  }
                  parent={versions.find(
                    ({ id }) => id === version.parent_ids[0],
                  )}
                  destination={destination}
                  {...actions}
                  showBase={(id) => {
                    setRight(version.id);
                    setLeft(id);
                    setActive("left");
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
            data-current={!hasFirst || visibleSide === "right"}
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
  format,
  version,
  parent,
  role,
  changes,
  paragraphId,
  jumpTo,
  choose,
  replace,
  review,
  clear,
  take,
  startEdit,
  showBase,
  destination,
}: CompareActions & {
  scene: Scene;
  format?: WritingFormat;
  version: SceneVersion;
  parent?: SceneVersion;
  role?: ReadingRole;
  changes?: RevisionChanges;
  paragraphId: (index: number) => string;
  jumpTo: (kind: ChangeKind, index: number) => void;
  destination: string;
  showBase: (id: string) => void;
}) {
  const { t } = useTranslation();
  const api = useApi();
  const project = useProject();
  const [inserted, setInserted] = useState<number>();
  const [taking, setTaking] = useState<number>();
  const lastJump = useRef<{ kind: ChangeKind; next: number } | undefined>(
    undefined,
  );
  const removedParagraphs = new Set(changes?.removed);
  const data = useQuery({
    queryKey: sceneKeys.version(project.id, scene.id, version.id, format),
    queryFn: ({ signal }) =>
      loadVersion(api, project.id, scene.id, version.id, signal, format),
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
  const heading =
    role === "base"
      ? t("scenes:compareBase", { title })
      : role === "revise"
        ? t("scenes:compareRevision", { title })
        : role === "continue"
          ? t("scenes:compareContinuation", { title })
          : title;
  const text = data.data?.content.text;
  const paragraphs = text?.split("\n") ?? [];
  const [focusedParagraph, setFocusedParagraph] = useState<number>();
  const tabbable =
    focusedParagraph ?? paragraphs.findIndex((paragraph) => paragraph.trim());
  const remarks = data.data?.content.remarks;
  const original = parent && !base.error ? base.data?.content : undefined;
  const appended =
    role === "continue" && original?.text && text?.startsWith(original.text)
      ? text.slice(original.text.length)
      : undefined;
  const seam =
    appended?.trimStart() && text
      ? text.length - appended.trimStart().length
      : undefined;
  let offset = 0;
  const rows = paragraphs.map((paragraph) => {
    const boundary =
      seam !== undefined && seam >= offset && seam < offset + paragraph.length
        ? seam - offset
        : undefined;
    offset += paragraph.length + 1;
    return { paragraph, boundary };
  });
  const baseNumber =
    parent && t("scenes:versionNumber", { number: parent.version_number });
  const parentTitle = parent?.title
    ? t("scenes:numberAndTitle", { number: baseNumber, title: parent.title })
    : baseNumber;
  const baseTitle = tool && isSceneEdit(tool) ? parentTitle : undefined;
  const cutRevision = revised && Boolean(version.stop);
  const instruction = run.data?.input.instruction;
  function visitChange(kind: ChangeKind) {
    const positions = changes?.[kind];
    if (!positions?.length) return;
    const next =
      lastJump.current?.kind === kind
        ? lastJump.current.next % positions.length
        : 0;
    lastJump.current = { kind, next: next + 1 };
    jumpTo(kind, positions[next]!);
  }
  return (
    <article className={styles.versionPage} data-origin={version.origin}>
      <header>
        <h3 className={role ? styles.roleTitle : undefined}>{heading}</h3>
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
        {role === "revise" && parent && (
          <p className={styles.versionMeta}>
            {t("scenes:reviseLegend", {
              version: t("scenes:versionNumber", {
                number: parent.version_number,
              }),
            })}
          </p>
        )}
        {role === "revise" && changes && (
          <div className={styles.revisionSummary}>
            <QuietAction
              disabled={!changes.rewritten.length}
              onClick={() => visitChange("rewritten")}
            >
              {t("scenes:editRewrittenCount", {
                count: changes.rewritten.length,
              })}
            </QuietAction>
            <QuietAction
              disabled={!changes.added.length}
              onClick={() => visitChange("added")}
            >
              {t("scenes:editAddedCount", { count: changes.added.length })}
            </QuietAction>
            <QuietAction
              disabled={!changes.removed.length}
              onClick={() => visitChange("removed")}
            >
              {t("scenes:editRemovedCount", { count: changes.removed.length })}
            </QuietAction>
          </div>
        )}
        {role !== "base" && typeof instruction === "string" && instruction && (
          <p className={styles.versionMeta}>
            {t("scenes:editInstruction")}{" "}
            <span lang={project.writing_language}>{instruction}</span>
          </p>
        )}
        {baseTitle && parentId && !role && (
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
        aria-label={heading}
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
        {rows.map(({ paragraph, boundary }, index) => {
          const mark = role === "revise" ? changes?.marks[index] : undefined;
          const removed = role === "base" && removedParagraphs.has(index);
          return (
            <div
              key={index}
              id={paragraphId(index)}
              tabIndex={-1}
              className={styles.paragraph}
            >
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
                {boundary === undefined ? (
                  <p>
                    {(mark || removed) && (
                      <span
                        className={styles.paragraphStatus}
                        data-unchanged={mark === "unchanged"}
                      >
                        {mark ? markerLabel(t, mark) : t("scenes:editRemoved")}
                      </span>
                    )}
                    <span lang={project.writing_language}>
                      {paragraph || "\u00a0"}
                    </span>
                  </p>
                ) : (
                  <>
                    {boundary > 0 && (
                      <p lang={project.writing_language}>
                        {paragraph.slice(0, boundary)}
                      </p>
                    )}
                    <div className={styles.continuationSeam}>
                      {t("scenes:continuationSeam")}
                    </div>
                    <p lang={project.writing_language}>
                      {paragraph.slice(boundary)}
                    </p>
                  </>
                )}
              </div>
            </div>
          );
        })}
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
                          previousInstruction:
                            typeof instruction === "string"
                              ? instruction
                              : undefined,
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
                        {editTool === "scene_revise"
                          ? t("scenes:reviseText")
                          : t("scenes:continueText")}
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
        {review && (
          <QuietAction onClick={() => review(version.id)}>
            {t("review:reviewVersion")}
          </QuietAction>
        )}
        <PrimaryAction onClick={() => (chosen ? clear() : choose(version))}>
          {chosen ? t("scenes:clearChoice") : t("scenes:chooseVersion")}
        </PrimaryAction>
      </footer>
    </article>
  );
}
