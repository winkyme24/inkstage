import { useTranslation } from "react-i18next";
import { Field, GrowingTextarea } from "../../shared/Fields";
import type { EditedSetting, Settings } from "./book-data";
import styles from "./Book.module.css";

export function BookSettings({
  settings,
  projectName,
  heading,
  onChange,
}: {
  settings: Settings;
  projectName: string;
  heading?: string;
  onChange: (
    key: EditedSetting,
    value: string | number | boolean | null,
  ) => void;
}) {
  const { t } = useTranslation();
  const pairs = [
    [
      "chapter_word",
      t("book:settings.chapterWord"),
      [
        ["章", t("book:settings.chapter")],
        ["回", t("book:settings.round")],
        ["节", t("book:settings.section")],
        ["none", t("book:settings.noWord")],
      ],
    ],
    [
      "volume_word",
      t("book:settings.volumeWord"),
      [
        ["卷", t("book:settings.volume")],
        ["部", t("book:settings.part")],
        ["none", t("book:settings.noWord")],
      ],
    ],
    [
      "numerals",
      t("book:settings.numerals"),
      [
        ["chinese", t("book:settings.chinese")],
        ["arabic", t("book:settings.arabic")],
      ],
    ],
    [
      "scene_break",
      t("book:settings.sceneBreak"),
      [
        ["empty_line", t("book:settings.emptyLine")],
        ["mark", t("book:settings.breakMark")],
        ["none", t("book:settings.noBreak")],
      ],
    ],
    [
      "missing_text",
      t("book:settings.missingText"),
      [
        ["placeholder", t("book:settings.placeholder")],
        ["omit", t("book:settings.omit")],
      ],
    ],
  ] as const;
  return (
    <details className={styles.settings}>
      <summary>{t("book:settings.title")}</summary>
      <div className={styles.settingsFields}>
        <Field
          label={t("book:settings.bookTitle")}
          control={(props) => (
            <input
              {...props}
              maxLength={500}
              value={settings.title ?? ""}
              placeholder={projectName}
              onChange={(event) =>
                onChange("title", event.target.value || null)
              }
            />
          )}
        />
        <Field
          label={t("book:settings.author")}
          control={(props) => (
            <input
              {...props}
              value={settings.author ?? ""}
              onChange={(event) => onChange("author", event.target.value)}
            />
          )}
        />
        <details>
          <summary>{t("book:settings.frontMatter")}</summary>
          <Field
            label={t("book:settings.synopsis")}
            control={(props) => (
              <GrowingTextarea
                {...props}
                rows={2}
                value={settings.synopsis ?? ""}
                limit={2000}
                onChange={(value) => onChange("synopsis", value)}
              />
            )}
          />
          <Field
            label={t("book:settings.note")}
            control={(props) => (
              <GrowingTextarea
                {...props}
                rows={2}
                value={settings.note ?? ""}
                limit={1000}
                onChange={(value) => onChange("note", value)}
              />
            )}
          />
          {settings.imported_front_matter?.length ? (
            <section className={styles.preview}>
              <h3>{t("book:settings.imported")}</h3>
              {settings.imported_front_matter.map((text, index) => (
                <p key={index}>{text}</p>
              ))}
            </section>
          ) : null}
        </details>
        {pairs.map(([key, label, options]) => (
          <Field
            key={key}
            label={label}
            control={(props) => (
              <select
                {...props}
                value={settings[key] ?? options[0][0]}
                onChange={(event) => onChange(key, event.target.value)}
              >
                {options.map(([value, text]) => (
                  <option value={value} key={value}>
                    {text}
                  </option>
                ))}
              </select>
            )}
          />
        ))}
        <Field
          label={t("book:settings.startingNumber")}
          control={(props) => (
            <input
              {...props}
              type="number"
              min={1}
              max={9999}
              value={settings.starting_number ?? 1}
              onChange={(event) =>
                onChange(
                  "starting_number",
                  event.target.value === ""
                    ? event.target.value
                    : event.target.valueAsNumber,
                )
              }
            />
          )}
        />
        <label>
          <input
            type="checkbox"
            checked={settings.paragraph_indent ?? true}
            onChange={(event) =>
              onChange("paragraph_indent", event.target.checked)
            }
          />{" "}
          {t("book:settings.indent")}
        </label>
        <details>
          <summary>{t("book:export.txt")}</summary>
          <Field
            label={t("book:settings.encoding")}
            control={(props) => (
              <select
                {...props}
                value={settings.text_encoding ?? "utf-8"}
                onChange={(event) =>
                  onChange("text_encoding", event.target.value)
                }
              >
                <option value="utf-8">UTF-8</option>
                <option value="gb18030">GB18030</option>
              </select>
            )}
          />
          <label>
            <input
              type="checkbox"
              checked={settings.empty_line_between_paragraphs ?? false}
              onChange={(event) =>
                onChange("empty_line_between_paragraphs", event.target.checked)
              }
            />{" "}
            {t("book:settings.paragraphLines")}
          </label>
        </details>
        <details>
          <summary>{t("book:export.docx")}</summary>
          <label>
            <input
              type="checkbox"
              checked={settings.word_chapter_page_break ?? true}
              onChange={(event) =>
                onChange("word_chapter_page_break", event.target.checked)
              }
            />{" "}
            {t("book:settings.pageBreak")}
          </label>
        </details>
        <section className={styles.preview}>
          <h3>{t("book:settings.preview")}</h3>
          <strong>{heading ?? t("book:settings.sampleHeading")}</strong>
          <p data-indent={settings.paragraph_indent ?? true}>
            {t("book:settings.sampleText")}
          </p>
        </section>
      </div>
    </details>
  );
}
