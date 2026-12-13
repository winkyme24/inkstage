import type { TFunction } from "i18next";
import type { components } from "../../api/schema";

export function describeLayoutMark(
  t: TFunction,
  mark?: components["schemas"]["LayoutMark"],
  screenplay = false,
): string {
  const automatic = t("book:contents.automaticNumber");
  if (!mark) return automatic;
  const starts = {
    volume: t("book:settings.volume"),
    chapter: screenplay
      ? t("script:episodeStart")
      : t("book:contents.chapterStart"),
    join: t("book:contents.joined"),
    continue: t("book:contents.continued"),
  };
  return (
    [
      mark.left_out ? t("book:contents.excluded") : undefined,
      mark.start && starts[mark.start],
      mark.heading ?? mark.title,
      mark.volume_heading ?? mark.volume_title,
    ]
      .filter(Boolean)
      .join(" · ") || automatic
  );
}
