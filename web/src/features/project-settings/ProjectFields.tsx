import { QuietAction } from "../../shared/Actions";
import { useRef, useState } from "react";
import { useTranslation } from "react-i18next";
import { Field } from "../../shared/Fields";
import type {
  Genre,
  ProjectFields as Values,
  TargetForm,
} from "./settings-data";
import { genres, rigours, targetForms } from "./settings-data";
import styles from "./Settings.module.css";

const languages = ["zh-CN", "en", "ja", "ko", "es", "fr"];

export function ProjectFields({
  value,
  update,
  errors,
}: {
  value: Values;
  update: <Key extends keyof Values>(field: Key, next: Values[Key]) => void;
  errors: Record<string, string>;
}) {
  const { t, i18n } = useTranslation();
  const [extraTargets, setExtraTargets] = useState(() =>
    value.target_forms.some((item) => targetForms.indexOf(item) >= 3),
  );
  const [genreChoice, setGenreChoice] = useState<Genre | "">("");
  const genrePicker = useRef<HTMLSelectElement>(null);
  const [editingLanguageTag, setEditingLanguageTag] = useState(false);
  const customLanguage =
    editingLanguageTag || !languages.includes(value.writing_language);
  const languageLabels: Record<string, string> = {
    "zh-CN": t("projects:languages.zh-CN"),
    en: t("projects:languages.en"),
    ja: t("projects:languages.ja"),
    ko: t("projects:languages.ko"),
    es: t("projects:languages.es"),
    fr: t("projects:languages.fr"),
  };
  const targetDescriptions: Record<TargetForm, string> = {
    novel: t("project-settings:targetNovel"),
    film: t("project-settings:targetFilm"),
    audio_drama: t("project-settings:targetAudio"),
    web_serial: t("project-settings:targetSerial"),
    short_drama: t("project-settings:targetShort"),
    series: t("project-settings:targetSeries"),
    animation: t("project-settings:targetAnimation"),
    comic: t("project-settings:targetComic"),
  };
  const rigourDescriptions = {
    high: t("project-settings:rigourHigh"),
    medium: t("project-settings:rigourMedium"),
    low: t("project-settings:rigourLow"),
  };
  const chosenTargets = extraTargets ? targetForms : targetForms.slice(0, 3);
  return (
    <>
      <fieldset className={styles.fields}>
        <legend className={styles.sectionTitle}>
          {t("project-settings:work")}
        </legend>
        <Field
          label={t("project-settings:name")}
          error={errors.name}
          control={(props) => (
            <input
              {...props}
              name="name"
              lang={value.writing_language}
              value={value.name}
              onChange={(event) => update("name", event.target.value)}
            />
          )}
        />
        <Field
          label={t("project-settings:language")}
          hint={t("project-settings:languageHelp")}
          error={!customLanguage ? errors.writing_language : undefined}
          control={(props) => (
            <select
              {...props}
              value={customLanguage ? "other" : value.writing_language}
              onChange={(event) => {
                const next = event.target.value;
                setEditingLanguageTag(next === "other");
                update("writing_language", next === "other" ? "" : next);
              }}
            >
              {(i18n.language.startsWith("zh")
                ? languages
                : ["en", "zh-CN", ...languages.slice(2)]
              ).map((code) => (
                <option key={code} value={code}>
                  {languageLabels[code]}
                </option>
              ))}
              <option value="other">
                {t("project-settings:otherLanguage")}
              </option>
            </select>
          )}
        />
        {customLanguage && (
          <Field
            label={t("project-settings:languageTag")}
            error={errors.writing_language}
            hint={t("project-settings:languageTagHint")}
            control={(props) => (
              <input
                {...props}
                name="writing_language"
                maxLength={255}
                value={value.writing_language}
                onChange={(event) =>
                  update("writing_language", event.target.value)
                }
              />
            )}
          />
        )}
        <Field
          label={t("project-settings:theme")}
          error={errors.theme}
          control={(props) => (
            <textarea
              {...props}
              className={styles.theme}
              rows={1}
              name="theme"
              lang={value.writing_language}
              value={value.theme}
              onChange={(event) => update("theme", event.target.value)}
            />
          )}
        />
        <Field
          label={t("project-settings:genres")}
          error={errors.genres}
          hint={t("project-settings:genresHint")}
          control={(props) => (
            <div className={styles.genreControls}>
              <div className={styles.genrePicker}>
                <select
                  {...props}
                  ref={genrePicker}
                  value={genreChoice}
                  onChange={(event) =>
                    setGenreChoice(
                      genres.find((entry) => entry === event.target.value) ??
                        "",
                    )
                  }
                >
                  <option value="">{t("project-settings:chooseGenres")}</option>
                  {genres
                    .filter((code) => !value.genres.includes(code))
                    .map((code) => (
                      <option key={code} value={code}>
                        {t(`common:codes.Genre.${code}`)}
                      </option>
                    ))}
                </select>
                <QuietAction
                  type="button"
                  disabled={!genreChoice || value.genres.length >= 5}
                  onClick={() => {
                    if (!genreChoice || value.genres.includes(genreChoice))
                      return;
                    update("genres", [...value.genres, genreChoice]);
                    setGenreChoice("");
                    genrePicker.current?.focus();
                  }}
                >
                  {t("project-settings:addGenre")}
                </QuietAction>
              </div>
              {value.genres.length > 0 && (
                <ul
                  className={styles.genreChoices}
                  aria-label={t("project-settings:chosenGenres")}
                >
                  {value.genres.map((code) => {
                    const genre = t(`common:codes.Genre.${code}`);
                    return (
                      <li key={code}>
                        <QuietAction
                          type="button"
                          aria-label={t("project-settings:removeGenre", {
                            genre,
                          })}
                          onClick={() => {
                            update(
                              "genres",
                              value.genres.filter((entry) => entry !== code),
                            );
                            genrePicker.current?.focus();
                          }}
                        >
                          {genre} <span aria-hidden="true">×</span>
                        </QuietAction>
                      </li>
                    );
                  })}
                </ul>
              )}
            </div>
          )}
        />
        {value.genres.includes("other") && (
          <Field
            label={t("project-settings:otherGenre")}
            error={errors.genre_other}
            control={(props) => (
              <input
                {...props}
                name="genre_other"
                lang={value.writing_language}
                value={value.genre_other}
                onChange={(event) => update("genre_other", event.target.value)}
              />
            )}
          />
        )}
        <Field
          label={t("project-settings:tags")}
          error={errors.tags}
          control={(props) => (
            <input
              {...props}
              name="tags"
              title={t("project-settings:tagsHint")}
              lang={value.writing_language}
              value={value.tags}
              onChange={(event) => update("tags", event.target.value)}
            />
          )}
        />
        <div
          className={styles.targets}
          role="group"
          aria-label={t("project-settings:targets")}
        >
          <span className={styles.label}>{t("project-settings:targets")}</span>
          <div className={styles.targetChoices}>
            {chosenTargets.map((form) => (
              <label key={form} title={targetDescriptions[form]}>
                <input
                  type="checkbox"
                  checked={value.target_forms.includes(form)}
                  onChange={(event) =>
                    update(
                      "target_forms",
                      event.target.checked
                        ? [...value.target_forms, form]
                        : value.target_forms.filter((entry) => entry !== form),
                    )
                  }
                />
                {t(`common:codes.TargetForm.${form}`)}
              </label>
            ))}
            <QuietAction
              type="button"
              aria-expanded={extraTargets}
              onClick={() => setExtraTargets(!extraTargets)}
            >
              {extraTargets
                ? t("project-settings:fewer")
                : t("project-settings:more")}
            </QuietAction>
          </div>
        </div>
      </fieldset>
      <fieldset className={styles.fields}>
        <legend className={styles.sectionTitle}>
          {t("project-settings:rigour")}
        </legend>
        <div className={styles.rigour}>
          {(["logic", "setting"] as const).map((field) => (
            <Field
              key={field}
              label={
                field === "logic"
                  ? t("project-settings:logic")
                  : t("project-settings:setting")
              }
              error={errors[`rigour.${field}`] || errors[field]}
              hint={rigourDescriptions[value[field]]}
              control={(props) => (
                <select
                  {...props}
                  title={rigourDescriptions[value[field]]}
                  value={value[field]}
                  onChange={(event) => {
                    const next = rigours.find(
                      (entry) => entry === event.target.value,
                    );
                    if (next) update(field, next);
                  }}
                >
                  {rigours.map((option) => (
                    <option
                      key={option}
                      value={option}
                      title={rigourDescriptions[option]}
                    >
                      {t(`common:codes.Rigour.${option}`)}
                    </option>
                  ))}
                </select>
              )}
            />
          ))}
        </div>
      </fieldset>
      <details className={styles.guide}>
        <summary>{t("project-settings:settingsGuide")}</summary>
        <ul>
          <li>{t("project-settings:nameHelp")}</li>
          <li>{t("project-settings:themeHelp")}</li>
          <li>{t("project-settings:genreHelp")}</li>
          <li>{t("project-settings:tagsHelp")}</li>
          <li>{t("project-settings:targetHelp")}</li>
          <li>{t("project-settings:logicHelp")}</li>
          <li>{t("project-settings:settingHelp")}</li>
        </ul>
        <dl>
          {rigours.map((level) => (
            <div key={level}>
              <dt>{t(`common:codes.Rigour.${level}`)}</dt>
              <dd>{rigourDescriptions[level]}</dd>
            </div>
          ))}
        </dl>
        <dl>
          {targetForms.map((form) => (
            <div key={form}>
              <dt>{t(`common:codes.TargetForm.${form}`)}</dt>
              <dd>{targetDescriptions[form]}</dd>
            </div>
          ))}
        </dl>
      </details>
    </>
  );
}
