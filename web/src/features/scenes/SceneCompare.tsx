import { useQuery } from "@tanstack/react-query";
import { useEffect, useState } from "react";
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
import type { SceneRun } from "./run-data";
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
};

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
  const project = useProject();
  const [left, setLeft] = useState<string>();
  const [right, setRight] = useState<string>();
  const [active, setActive] = useState<"left" | "right">("left");
  const first = live
    ? versions.find(({ run_id }) => run_id === live.id)
    : (versions.find(({ id }) => id === left) ?? versions[0]);
  const second = live
    ? undefined
    : (versions.find(({ id }) => id === right && id !== first?.id) ??
      versions.find(({ id }) => id !== first?.id));
  useEffect(() => {
    if (!live && first && left !== first.id) setLeft(first.id);
    if (!live && second && right !== second.id) setRight(second.id);
  }, [first, second, left, right, live]);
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
      {first && (second || live) && (
        <div className={styles.compareSwitch}>
          <QuietAction
            aria-pressed={active === "left"}
            onClick={() => setActive("left")}
          >
            {t("scenes:versionNumber", { number: first.version_number })}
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
        data-single={(!second && (!live || !first)) || undefined}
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
                  format={format}
                  version={version}
                  destination={destination}
                  {...actions}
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
            data-current={!first || active === "right"}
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
  choose,
  replace,
  clear,
  take,
  destination,
}: CompareActions & {
  scene: Scene;
  format?: WritingFormat;
  version: SceneVersion;
  destination: string;
}) {
  const { t } = useTranslation();
  const api = useApi();
  const project = useProject();
  const [inserted, setInserted] = useState<number>();
  const [taking, setTaking] = useState<number>();
  const data = useQuery({
    queryKey: sceneKeys.version(project.id, scene.id, version.id, format),
    queryFn: ({ signal }) =>
      loadVersion(api, project.id, scene.id, version.id, signal, format),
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
        {remarks && (
          <details className={styles.remarks} open={!remarks.includes("\n")}>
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
            <p lang={project.writing_language}>{paragraph || "\u00a0"}</p>
          </div>
        ))}
      </div>
      <footer className={styles.versionFoot}>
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
