import { useQuery } from "@tanstack/react-query";
import { useRef, useState } from "react";
import type { ComponentProps } from "react";
import { useTranslation } from "react-i18next";
import { ApiError } from "../../api/errors";
import { PrimaryAction, QuietAction } from "../../shared/Actions";
import { ConfirmDialog } from "../../shared/Dialog";
import { Field } from "../../shared/Fields";
import { Notice } from "../../shared/Notice";
import { ErrorState, LoadingState } from "../../shared/RegionStates";
import { EditorFrame } from "../../shared/ScreenLayout";
import { useApi } from "../../shell/api-context";
import { useProject } from "../../shell/project-context";
import { BookReport, downloadBook, loadBookReport } from "../book/public";
import { scriptKeys } from "./data";
import type { Mark, Scene, Settings } from "./data";
import styles from "./Script.module.css";

export function ScriptExport({
  project,
  scenes,
  current,
  settings,
  mark,
  pending,
  status,
  onSave,
  update,
  changeMark,
  reveal,
}: {
  project: string;
  scenes: Scene[];
  current?: Scene;
  settings: Settings;
  mark?: Mark;
  pending: boolean;
  status: ComponentProps<typeof EditorFrame>["status"];
  onSave(): void;
  update(key: string, value: string | boolean | null): void;
  changeMark(mark: Mark): void;
  reveal(id: string): void;
}) {
  const { t } = useTranslation();
  const api = useApi();
  const { writing_language } = useProject();
  const [format, setFormat] = useState<"docx" | "txt">();
  const [first, setFirst] = useState("");
  const [last, setLast] = useState("");
  const [failure, setFailure] = useState<string>();
  const downloading = useRef(false);
  const whole = useQuery({
    queryKey: [...scriptKeys.report(project), "docx"],
    queryFn: ({ signal }) =>
      loadBookReport(api, project, signal, { format: "docx" }, "screenplay"),
  });
  const episodes = whole.data?.chapters ?? [];
  const begin = episodes.findIndex(({ scene_id }) => scene_id === first);
  const end = episodes.findIndex(({ scene_id }) => scene_id === last);
  const valid = (!first && !last) || (begin >= 0 && end >= begin);
  const range = first && last ? { first_scene: first, last_scene: last } : {};
  const report = useQuery({
    queryKey: [...scriptKeys.report(project), format ?? "docx", first, last],
    enabled: Boolean(format && valid),
    queryFn: ({ signal }) =>
      loadBookReport(
        api,
        project,
        signal,
        { format: format ?? "docx", ...range },
        "screenplay",
      ),
  });
  const index = new Map(scenes.map((scene) => [scene.id, scene]));
  const reviewed =
    valid && report.data && !report.isFetching && !report.isError;

  async function download() {
    if (!format || pending || !reviewed || downloading.current) return false;
    downloading.current = true;
    setFailure(undefined);
    try {
      await downloadBook(api, project, format, range, "screenplay");
      setFormat(undefined);
    } catch (error) {
      setFailure(
        error instanceof ApiError ? error.message : t("errors:unexpected"),
      );
      return false;
    } finally {
      downloading.current = false;
    }
  }

  const review = (report: typeof whole) =>
    report.error ? (
      <ErrorState
        message={report.error.message}
        retry={() => void report.refetch()}
      />
    ) : report.data ? (
      <>
        <BookReport
          screenplay
          report={report.data}
          scenes={index}
          deleted={new Map()}
          projectId={project}
          reveal={(id) => {
            setFormat(undefined);
            reveal(id);
          }}
          writingLanguage={writing_language}
        />
        {!!report.data.doubtful_lines.length && (
          <details>
            <summary>
              {t("script:reportDoubtful", {
                count: report.data.doubtful_lines.length,
              })}
            </summary>
            <ul>
              {report.data.doubtful_lines.map(({ scene_id, lines }) => (
                <li key={scene_id}>
                  <QuietAction
                    onClick={() => {
                      setFormat(undefined);
                      reveal(scene_id);
                    }}
                  >
                    {index.get(scene_id)?.title ?? t("script:unavailableScene")}
                  </QuietAction>
                  {" · "}
                  {t("script:reportLines", { lines: lines.join(", ") })}
                </li>
              ))}
            </ul>
          </details>
        )}
      </>
    ) : (
      <LoadingState />
    );

  return (
    <section className={styles.export} aria-label={t("book:export.title")}>
      {review(whole)}
      <details className={styles.settings}>
        <summary>{t("book:settings.title")}</summary>
        <EditorFrame status={status} onSave={onSave}>
          <Field
            label={t("script:scriptTitle")}
            control={(props) => (
              <input
                {...props}
                value={settings.title ?? ""}
                onChange={(event) =>
                  update("title", event.target.value || null)
                }
              />
            )}
          />
          <Field
            label={t("book:settings.author")}
            control={(props) => (
              <input
                {...props}
                value={settings.author}
                onChange={(event) => update("author", event.target.value)}
              />
            )}
          />
          <Field
            label={t("script:kind")}
            control={(props) => (
              <select
                {...props}
                value={settings.screenplay_kind}
                onChange={(event) =>
                  update("screenplay_kind", event.target.value)
                }
              >
                {(["film", "series", "short_series"] as const).map((value) => (
                  <option key={value} value={value}>
                    {t(`common:codes.ScreenplayKind.${value}`)}
                  </option>
                ))}
              </select>
            )}
          />
          <Field
            label={t("script:numbering")}
            control={(props) => (
              <select
                {...props}
                value={settings.scene_numbering}
                onChange={(event) =>
                  update("scene_numbering", event.target.value)
                }
              >
                {(["continuous", "per_episode"] as const).map((value) => (
                  <option key={value} value={value}>
                    {t(`common:codes.SceneNumbering.${value}`)}
                  </option>
                ))}
              </select>
            )}
          />
          <Field
            label={t("script:adaptationNotes")}
            control={(props) => (
              <textarea
                {...props}
                maxLength={1000}
                value={settings.adaptation_notes}
                onChange={(event) =>
                  update("adaptation_notes", event.target.value)
                }
              />
            )}
          />
          <Field
            label={t("book:settings.encoding")}
            control={(props) => (
              <select
                {...props}
                value={settings.text_encoding}
                onChange={(event) =>
                  update("text_encoding", event.target.value)
                }
              >
                <option value="utf-8">
                  {t("common:codes.TextEncoding.utf-8")}
                </option>
                <option value="gb18030">
                  {t("common:codes.TextEncoding.gb18030")}
                </option>
              </select>
            )}
          />
          <Field
            label={t("book:settings.missingText")}
            control={(props) => (
              <select
                {...props}
                value={settings.missing_text}
                onChange={(event) => update("missing_text", event.target.value)}
              >
                <option value="placeholder">
                  {t("book:settings.placeholder")}
                </option>
                <option value="omit">{t("book:settings.omit")}</option>
              </select>
            )}
          />
          <label>
            <input
              type="checkbox"
              checked={settings.allow_voice_over}
              onChange={(event) =>
                update("allow_voice_over", event.target.checked)
              }
            />{" "}
            {t("script:allowVoiceOver")}
          </label>
          {current && (
            <fieldset>
              <legend>{current.title}</legend>
              <label>
                <input
                  type="checkbox"
                  checked={Boolean(mark?.left_out)}
                  onChange={(event) =>
                    changeMark({
                      ...mark,
                      scene_id: current.id,
                      left_out: event.target.checked,
                    })
                  }
                />{" "}
                {t("script:exclude")}
              </label>
              <label>
                <input
                  type="checkbox"
                  checked={mark?.start === "chapter"}
                  disabled={mark?.left_out}
                  onChange={(event) =>
                    changeMark({
                      ...mark,
                      scene_id: current.id,
                      left_out: mark?.left_out ?? false,
                      start: event.target.checked ? "chapter" : null,
                      heading: event.target.checked ? mark?.heading : null,
                    })
                  }
                />{" "}
                {t("script:episodeStart")}
              </label>
              {mark?.start === "chapter" && !mark.left_out && (
                <Field
                  label={t("script:episodeHeading")}
                  control={(props) => (
                    <input
                      {...props}
                      value={mark.heading ?? ""}
                      onChange={(event) =>
                        changeMark({
                          ...mark,
                          heading: event.target.value || null,
                        })
                      }
                    />
                  )}
                />
              )}
            </fieldset>
          )}
        </EditorFrame>
      </details>
      {pending && <p>{t("book:export.saveFirst")}</p>}
      <div className={styles.actions}>
        <PrimaryAction
          disabled={pending || !scenes.length}
          onClick={() => {
            setFailure(undefined);
            setFormat("docx");
          }}
        >
          {t("common:codes.FileFormat.docx")}
        </PrimaryAction>
        <QuietAction
          disabled={pending || !scenes.length}
          onClick={() => {
            setFailure(undefined);
            setFormat("txt");
          }}
        >
          {t("common:codes.FileFormat.txt")}
        </QuietAction>
      </div>
      {format && (
        <ConfirmDialog
          open
          title={t("script:reviewFormat", {
            format: t(`common:codes.FileFormat.${format}`),
          })}
          confirmLabel={t("book:export.download")}
          confirmDisabled={!reviewed || pending}
          onOpenChange={(open) => {
            if (!open) setFormat(undefined);
          }}
          onConfirm={download}
        >
          {failure && <Notice tone="warning">{failure}</Notice>}
          {episodes.length > 1 && (
            <fieldset>
              <legend>{t("script:episodeRange")}</legend>
              <Field
                label={t("script:firstEpisode")}
                control={(props) => (
                  <select
                    {...props}
                    value={first}
                    onChange={(event) => {
                      setFirst(event.target.value);
                      setLast(event.target.value);
                    }}
                  >
                    <option value="">{t("script:wholeScreenplay")}</option>
                    {episodes.map(({ scene_id }) => (
                      <option key={scene_id} value={scene_id}>
                        {index.get(scene_id)?.title ??
                          t("script:unavailableScene")}
                      </option>
                    ))}
                  </select>
                )}
              />
              <Field
                label={t("script:lastEpisode")}
                control={(props) => (
                  <select
                    {...props}
                    value={last}
                    disabled={!first}
                    onChange={(event) => setLast(event.target.value)}
                  >
                    <option value="">{t("script:wholeScreenplay")}</option>
                    {episodes.slice(Math.max(0, begin)).map(({ scene_id }) => (
                      <option key={scene_id} value={scene_id}>
                        {index.get(scene_id)?.title ??
                          t("script:unavailableScene")}
                      </option>
                    ))}
                  </select>
                )}
              />
            </fieldset>
          )}
          {valid ? (
            review(report)
          ) : (
            <Notice tone="warning">{t("script:chooseRangeAgain")}</Notice>
          )}
        </ConfirmDialog>
      )}
    </section>
  );
}
