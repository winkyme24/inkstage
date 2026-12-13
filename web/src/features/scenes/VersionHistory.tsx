import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useMemo, useState } from "react";
import { useTranslation } from "react-i18next";
import { ApiError } from "../../api/errors";
import { PrimaryAction, QuietAction } from "../../shared/Actions";
import { DataTable } from "../../shared/Collection";
import { DraftDialog } from "../../shared/Dialog";
import { Field } from "../../shared/Fields";
import { Notice } from "../../shared/Notice";
import type { DraftStore } from "../../shared/draft-store";
import { useDraftedRecord } from "../../shared/useDraftedRecord";
import {
  EmptyState,
  ErrorState,
  LoadingState,
} from "../../shared/RegionStates";
import { useApi } from "../../shell/api-context";
import { useProject } from "../../shell/project-context";
import { useSignedInUser } from "../../shell/user-context";
import { listVersions, loadVersion, saveVersionNote } from "./draft-data";
import type { SceneVersion, WritingFormat } from "./draft-data";
import { sceneKeys } from "./keys";
import type { Scene } from "./scene-data";
import { scopeFor } from "./scene-data";
import styles from "./SceneDraft.module.css";

type VersionActions = {
  choose: (version: SceneVersion) => void;
  replace: (version: SceneVersion) => void;
  erase: (version: SceneVersion) => void;
};

export function ChosenMark({ children }: { children: string }) {
  return (
    <span className={styles.chosenMark}>
      <svg aria-hidden="true" viewBox="0 0 24 24">
        <path
          d="M6 3h12v18l-6-4-6 4zM9 9l2 2 4-4"
          strokeLinecap="round"
          strokeLinejoin="round"
        />
      </svg>
      {children}
    </span>
  );
}

export function ErasureWarning({ screenplay }: { screenplay?: boolean }) {
  const { t } = useTranslation();
  return (
    <>
      <p className={styles.erasureWarning}>{t("scenes:irreversible")}</p>
      <p>{t("scenes:olderCopies")}</p>
      {!screenplay && <p>{t("script:sourceErasureHelp")}</p>}
    </>
  );
}

export function VersionHistory({
  scene,
  format,
  store,
  onDialog,
  clear,
  ...actions
}: VersionActions & {
  scene: Scene;
  format?: WritingFormat;
  store: DraftStore;
  onDialog: (open: boolean) => void;
  clear: () => void;
}) {
  const { t, i18n } = useTranslation();
  const api = useApi();
  const project = useProject();
  const [openId, setOpenId] = useState<string>();
  const query = useQuery({
    queryKey: sceneKeys.versions(project.id, scene.id, format),
    queryFn: ({ signal }) =>
      listVersions(api, project.id, scene.id, signal, format),
  });
  const versions = query.data ?? [];
  const open = versions.find(({ id }) => id === openId);
  const numbers = new Map(
    versions.map((version) => [version.id, version.version_number]),
  );
  const date = new Intl.DateTimeFormat(i18n.language, {
    dateStyle: "medium",
    timeStyle: "short",
  });

  function title(version: SceneVersion) {
    const number = t("scenes:versionNumber", {
      number: version.version_number,
    });
    return version.title
      ? t("scenes:numberAndTitle", { number, title: version.title })
      : number;
  }
  function close() {
    setOpenId(undefined);
    onDialog(false);
  }

  return (
    <section className={styles.history}>
      <h2>{t("scenes:history")}</h2>
      {query.isPending ? (
        <LoadingState />
      ) : query.error ? (
        <ErrorState
          message={query.error.message}
          retry={() => void query.refetch()}
        />
      ) : versions.length === 0 ? (
        <EmptyState
          title={t("scenes:noVersions")}
          description={t("scenes:noVersionsHelp")}
        />
      ) : (
        <DataTable
          caption={t("scenes:history")}
          captionStyle="hidden"
          compact
          rows={versions}
          rowId={(version) => version.id}
          columns={[
            {
              id: "version",
              kind: "rowHeader",
              label: t("scenes:versionHeading"),
              cell: (version) => (
                <>
                  <strong>{title(version)}</strong>
                  {version.id === scene.chosen_version_id && (
                    <ChosenMark>{t("scenes:chosen")}</ChosenMark>
                  )}
                  <div className={styles.versionOrigin}>
                    {t(`common:codes.Origin.${version.origin}`)}
                  </div>
                  <time dateTime={version.created_at}>
                    {date.format(new Date(version.created_at))}
                  </time>
                  {version.stop && <div>{t("scenes:unfinished")}</div>}
                </>
              ),
            },
            {
              id: "saved",
              label: t("scenes:whySaved"),
              cell: (version) => (
                <>
                  <div>{t(`common:codes.SavedAs.${version.saved_as}`)}</div>
                  {version.parent_ids.length > 0 && (
                    <div>
                      {t("scenes:versionParents", {
                        versions: version.parent_ids
                          .map((id) =>
                            numbers.has(id)
                              ? t("scenes:versionNumber", {
                                  number: numbers.get(id),
                                })
                              : t("scenes:unavailableVersion"),
                          )
                          .join(t("scenes:versionSeparator")),
                      })}
                    </div>
                  )}
                  {version.note && (
                    <div lang={project.writing_language}>{version.note}</div>
                  )}
                </>
              ),
            },
            {
              id: "length",
              label: t("scenes:versionLength"),
              kind: "number",
              cell: ({ char_count }) =>
                new Intl.NumberFormat(i18n.language).format(char_count),
            },
            {
              id: "read",
              label: t("scenes:actions"),
              kind: "actions",
              cell: (version) => (
                <div className={styles.historyActions}>
                  <QuietAction
                    aria-label={
                      version.id === scene.chosen_version_id
                        ? undefined
                        : t("scenes:readVersionNamed", {
                            title: title(version),
                          })
                    }
                    onClick={() => {
                      setOpenId(version.id);
                      onDialog(true);
                    }}
                  >
                    {version.id === scene.chosen_version_id
                      ? format === "screenplay"
                        ? t("script:readChosen")
                        : t("scenes:readChosen")
                      : t("scenes:readVersion")}
                  </QuietAction>
                  {version.id === scene.chosen_version_id && (
                    <QuietAction onClick={clear}>
                      {t("scenes:clearChoice")}
                    </QuietAction>
                  )}
                </div>
              ),
            },
          ]}
        />
      )}
      {open && (
        <ReadVersion
          key={open.id}
          scene={scene}
          format={format}
          store={store}
          version={open}
          title={title(open)}
          close={close}
          choose={(v) => {
            close();
            actions.choose(v);
          }}
          replace={(v) => {
            close();
            actions.replace(v);
          }}
          erase={(v) => {
            close();
            actions.erase(v);
          }}
        />
      )}
    </section>
  );
}

function ReadVersion({
  scene,
  format,
  store,
  version,
  title,
  close,
  ...actions
}: VersionActions & {
  scene: Scene;
  format?: WritingFormat;
  store: DraftStore;
  version: SceneVersion;
  title: string;
  close: () => void;
}) {
  const { t } = useTranslation();
  const api = useApi();
  const project = useProject();
  const account = useSignedInUser();
  const cache = useQueryClient();
  const [review, setReview] = useState<string | null>();
  const scope = useMemo(
    () => scopeFor(account.id, project.id, "scene-version-note", version.id),
    [account.id, project.id, version.id],
  );
  const query = useQuery({
    queryKey: sceneKeys.version(project.id, scene.id, version.id, format),
    queryFn: ({ signal }) =>
      loadVersion(api, project.id, scene.id, version.id, signal, format),
  });
  const editor = useDraftedRecord({
    store,
    scope,
    record: query.data ?? version,
    fields: (row) => ({ note: row.note ?? "", expected: row.note }),
    title: () => title,
    revision: () => 0,
    versioned: false,
    automatic: false,
    merge: (row, fields) => ({ ...row, note: fields.note ?? row.note }),
    load: () =>
      loadVersion(api, project.id, scene.id, version.id, undefined, format),
    write: async (snapshot) => {
      try {
        return await saveVersionNote(
          api,
          project.id,
          scene.id,
          { ...version, note: snapshot.fields.expected ?? null },
          snapshot.fields.note || null,
          format,
        );
      } catch (error) {
        if (
          error instanceof ApiError &&
          error.code === "scenes.note_conflict"
        ) {
          const latest = await loadVersion(
            api,
            project.id,
            scene.id,
            version.id,
            undefined,
            format,
          );
          setReview(latest.note);
        }
        throw error;
      }
    },
    reviewUnknown: async (snapshot, latest) =>
      latest.note === (snapshot.fields.note || null)
        ? "confirmed"
        : latest.note === (snapshot.fields.expected ?? null)
          ? "retry"
          : undefined,
    onSaved: () => {
      setReview(undefined);
      void cache.invalidateQueries({
        queryKey: sceneKeys.versions(project.id, scene.id, format),
      });
    },
  });
  const note = editor.values.note;
  const noteTooLong = Array.from(note).length > 200;
  const noteChanged = Boolean(editor.draft);
  const busy = editor.status.state === "saving";

  const chosen = version.id === scene.chosen_version_id;
  return (
    <DraftDialog
      open
      wide
      title={title}
      dirty={noteChanged}
      discard={() => editor.discard()}
      busy={busy}
      onOpenChange={(open) => {
        if (!open) close();
      }}
      actions={
        <>
          <QuietAction
            disabled={noteChanged || busy || chosen}
            onClick={() => actions.erase(version)}
          >
            {t("scenes:eraseVersion")}
          </QuietAction>
          <QuietAction
            disabled={noteChanged || busy}
            onClick={() => actions.replace(version)}
          >
            {t("scenes:replaceDraft")}
          </QuietAction>
          <PrimaryAction
            disabled={noteChanged || busy || chosen}
            onClick={() => actions.choose(version)}
          >
            {t("scenes:chooseVersion")}
          </PrimaryAction>
        </>
      }
    >
      <p>
        {t(`common:codes.Origin.${version.origin}`)}
        {chosen && <> · {t("scenes:chosen")}</>}
        {version.stop && <> · {t("scenes:unfinished")}</>}
      </p>
      {query.isPending ? (
        <LoadingState />
      ) : query.error ? (
        <ErrorState
          message={query.error.message}
          retry={() => void query.refetch()}
        />
      ) : (
        <div className={styles.versionText} lang={project.writing_language}>
          {query.data?.content.text}
        </div>
      )}
      <div {...editor.fieldEvents}>
        <Field
          label={t("scenes:versionNote")}
          control={(props) => (
            <textarea
              {...props}
              rows={2}
              value={note}
              onChange={(event) =>
                editor.stage({
                  note: event.currentTarget.value,
                  expected: editor.values.expected,
                })
              }
              lang={project.writing_language}
            />
          )}
        />
        <QuietAction
          disabled={!noteChanged || busy || review !== undefined || noteTooLong}
          onClick={() => void editor.save()}
        >
          {t("scenes:saveVersionNote")}
        </QuietAction>
        {noteTooLong && (
          <Notice tone="warning">{t("scenes:versionNoteTooLong")}</Notice>
        )}
        {review !== undefined && (
          <Notice
            tone="warning"
            action={
              <QuietAction
                onClick={() => {
                  editor.stage({ expected: review });
                  setReview(undefined);
                }}
              >
                {t("scenes:keepEdits")}
              </QuietAction>
            }
          >
            {t("scenes:versionNoteConflict")}
            {review && <p lang={project.writing_language}>{review}</p>}
          </Notice>
        )}
        {!editor.stored && (
          <Notice tone="warning">{t("scenes:storageFailure")}</Notice>
        )}
        {editor.status.state === "failed" && review === undefined && (
          <Notice tone="warning">{editor.status.reason}</Notice>
        )}
      </div>
      {chosen && <p>{t("scenes:clearBeforeErase")}</p>}
    </DraftDialog>
  );
}
