import { useTranslation } from "react-i18next";
import type { components } from "../../api/schema";
import { QuietAction, QuietLink } from "../../shared/Actions";
import { Notice } from "../../shared/Notice";

export type GroupingChange = components["schemas"]["LayoutChange"];

export function GroupingNotice({
  projectId,
  changes,
  names,
  onRestoreHeading,
}: {
  projectId: string;
  changes: readonly GroupingChange[];
  names: ReadonlyMap<string, string>;
  onRestoreHeading?: (mark: components["schemas"]["LayoutMark"]) => void;
}) {
  const { t } = useTranslation();
  const novel = `/p/${projectId}/book`;
  return changes.map((change, index) => {
    if (
      change.code === "start_retained" &&
      change.other_scene_id === change.scene_id
    )
      return null;
    const title = (id?: string | null) =>
      (id ? names.get(id) : undefined) ?? t("book:notice.scene");
    const subject = change.scene_title ?? title(change.scene_id);
    const other = change.other_scene_title ?? title(change.other_scene_id);
    const previous =
      change.previous_scene_title ?? title(change.previous_scene_id);
    const part =
      change.form === "novel"
        ? t("book:notice.chapter")
        : t("book:notice.episode");
    const group = change.chapter
      ? t("book:notice.namedGroup", { part, name: change.chapter })
      : t("book:notice.unnamedGroup", { part });
    const volume = change.volume
      ? t("book:notice.namedVolume", { name: change.volume })
      : undefined;
    const originalHeading = [change.volume, change.chapter]
      .filter(Boolean)
      .join(" · ");
    const words = {
      subject,
      other,
      previous,
      group,
      volume: volume ?? t("book:notice.noVolume"),
    };
    const message = (() => {
      switch (change.code) {
        case "chapter_transferred":
          return t("book:notice.chapterTransferred", words);
        case "volume_transferred":
          return t("book:notice.volumeTransferred", words);
        case "volume_empty":
          return t("book:notice.volumeEmpty", words);
        case "volume_changed":
          return volume
            ? t("book:notice.volumeChanged", words)
            : t("book:notice.volumeRemoved", words);
        case "marks_restored":
          return change.chapter
            ? t("book:notice.marksRestored", words)
            : t("book:notice.restoredOutside", words);
        case "start_retained":
          return t("book:notice.startRetained", words);
        case "import_start_available":
          return originalHeading
            ? t("book:notice.importHeadingAvailable", {
                subject,
                heading: originalHeading,
              })
            : t("book:notice.importGroupingAvailable", words);
        case "volume_closed":
          return t("book:notice.volumeClosed", words);
        case "volume_moved":
          return t("book:notice.volumeMoved", words);
        case "scene_joined":
          return t("book:notice.sceneJoined", words);
        case "chapter_changed":
          return t("book:notice.chapterChanged", words);
        case "break_added":
          return change.previous_scene_id
            ? t("book:notice.breakAdded", words)
            : t("book:notice.breakAtStart", words);
      }
    })();
    const restore =
      change.code === "start_retained" &&
      change.other_scene_id &&
      change.other_scene_id !== change.scene_id;
    const offeredMark = change.original_mark;
    const target =
      change.form === "screenplay"
        ? `/p/${projectId}/scenes/${change.other_scene_id ?? change.scene_id}`
        : novel +
          "?" +
          new URLSearchParams(
            restore
              ? { scene: change.scene_id, giveStart: change.other_scene_id! }
              : offeredMark
                ? { scene: change.scene_id, restoreHeading: "1" }
                : {
                    scene:
                      change.code === "import_start_available"
                        ? change.scene_id
                        : (change.other_scene_id ?? change.scene_id),
                  },
          );
    return (
      <Notice
        key={`${change.code}:${change.scene_id}:${index}`}
        density="compact"
        tone={change.code === "marks_restored" ? "success" : "info"}
        action={
          offeredMark && onRestoreHeading ? (
            <QuietAction onClick={() => onRestoreHeading(offeredMark)}>
              {t("book:notice.restoreImportHeading")}
            </QuietAction>
          ) : (
            <QuietLink to={target}>
              {change.form !== "novel"
                ? t("book:notice.reviewScene")
                : restore
                  ? t("book:notice.giveStart")
                  : offeredMark
                    ? t("book:notice.restoreImportHeading")
                    : change.code === "import_start_available"
                      ? t("book:notice.reviewOriginalMark")
                      : t("book:notice.reviewBook")}
            </QuietLink>
          )
        }
      >
        {message}
        {volume &&
        ![
          "volume_transferred",
          "volume_changed",
          "volume_empty",
          "volume_closed",
          "volume_moved",
          "import_start_available",
        ].includes(change.code)
          ? " " + t("book:notice.inVolume", { volume })
          : ""}
      </Notice>
    );
  });
}
