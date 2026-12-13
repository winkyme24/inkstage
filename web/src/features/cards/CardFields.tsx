import { QuietAction } from "../../shared/Actions";
import { useTranslation } from "react-i18next";
import {
  CollapsibleSection,
  Field,
  GrowingTextarea,
} from "../../shared/Fields";
import type { DraftValue } from "../../shared/draft-store";
import { useProject } from "../../shell/project-context";
import { object, rows, string } from "./card-data";
import type { Kind } from "./card-data";
import { ReferencePicker } from "./ReferencePicker";
import styles from "./Cards.module.css";

type FieldEntry = { path: string; label: string; long?: boolean };

export function useCardLabels() {
  const { t } = useTranslation();
  const fields = {
    name: t("cards:name"),
    aliases: t("cards:aliases"),
    summary: t("cards:summary"),
    note: t("cards:note"),
    secret: t("cards:secret"),
    provenance: t("cards:provenance"),
    sources: t("cards:sources"),
    "data.extra_fields": t("cards:extra"),
    "data.relations": t("cards:relations"),
    "data.parent_place_id": t("cards:parent"),
    "data.initial_holder_id": t("cards:holder"),
  };
  const persona: FieldEntry[] = [
    { path: "data.persona.role", label: t("cards:role") },
    { path: "data.persona.temperament", label: t("cards:temperament") },
    { path: "data.persona.goals", label: t("cards:goals") },
    { path: "data.persona.appearance", label: t("cards:appearance") },
    { path: "data.persona.voice", label: t("cards:voice") },
    { path: "data.persona.background", label: t("cards:background") },
  ];
  const hidden: FieldEntry[] = [
    { path: "data.true_self.identity", label: t("cards:identity") },
    { path: "data.true_self.motive", label: t("cards:motive") },
    { path: "data.true_self.hides", label: t("cards:hides"), long: true },
  ];
  const description = {
    path: "data.description",
    label: t("cards:description"),
    long: true,
  };
  const byKind: Record<Exclude<Kind, "character">, FieldEntry[]> = {
    place: [
      description,
      { path: "data.atmosphere", label: t("cards:atmosphere"), long: true },
    ],
    faction: [
      description,
      { path: "data.livelihood", label: t("cards:livelihood") },
      { path: "data.practice", label: t("cards:practice") },
      { path: "data.structure", label: t("cards:structure"), long: true },
    ],
    item: [
      description,
      { path: "data.significance", label: t("cards:significance"), long: true },
    ],
    lore: [{ path: "data.content", label: t("cards:content"), long: true }],
  };
  return {
    fields,
    persona,
    hidden,
    byKind,
    labels: {
      ...Object.fromEntries(
        [...persona, ...hidden, ...Object.values(byKind).flat()].map(
          ({ path, label }) => [path, label],
        ),
      ),
      ...fields,
    } as Record<string, string>,
  };
}

export function CardText({
  label,
  value,
  change,
  error,
  long,
  limit = 2000,
}: {
  label: string;
  value: DraftValue;
  change: (value: string) => void;
  error?: string;
  long?: boolean;
  limit?: number;
}) {
  const { t } = useTranslation();
  const { writing_language: language } = useProject();
  const text = string(value);
  const count = Array.from(text).length;
  return (
    <Field
      label={label}
      error={error}
      className={styles.field}
      hint={
        !long && count >= limit * 0.9
          ? t("patterns:characterCount", { length: count, limit })
          : undefined
      }
      control={(props) =>
        long ? (
          <GrowingTextarea
            {...props}
            variant="compact"
            lang={language}
            value={text}
            onChange={change}
            limit={count >= limit * 0.9 ? limit : undefined}
          />
        ) : (
          <input
            {...props}
            lang={language}
            value={text}
            onChange={(event) => change(event.target.value)}
          />
        )
      }
    />
  );
}

type Editor = {
  project: string;
  kind: Kind;
  cardId: string;
  get: (path: string) => DraftValue;
  change: (path: string, value: DraftValue) => void;
  errors: Record<string, string>;
};

function RowEditor({
  fields,
  values,
  update,
  add,
  remove,
  addLabel,
  removeLabel,
  error,
}: {
  fields: readonly { key: string; label: string }[];
  values: Record<string, DraftValue>[];
  update: (index: number, key: string, value: string) => void;
  add: () => void;
  remove: (index: number) => void;
  addLabel: string;
  removeLabel: string;
  error?: (index: number, field: string) => string | undefined;
}) {
  return (
    <div className={styles.formGroup}>
      {values.map((row, index) => (
        <div className={styles.repeatRow} key={index}>
          {fields.map(({ key, label }) => (
            <CardText
              key={key}
              label={label}
              value={row[key] ?? ""}
              error={error?.(index, key)}
              change={(value) => update(index, key, value)}
            />
          ))}
          <QuietAction type="button" onClick={() => remove(index)}>
            {removeLabel}
          </QuietAction>
        </div>
      ))}
      <QuietAction type="button" onClick={add}>
        {addLabel}
      </QuietAction>
    </div>
  );
}

function replaceRow(
  values: Record<string, DraftValue>[],
  index: number,
  value: Record<string, DraftValue>,
) {
  return values.map((row, current) =>
    current === index ? { ...row, ...value } : row,
  );
}

function Details({ project, kind, get, change, errors }: Editor) {
  const { t } = useTranslation();
  const { fields } = useCardLabels();
  const relations = rows(get("data.relations"));
  const sources = rows(get("sources"));
  const extra = rows(get("data.extra_fields"));
  const missing = relations.filter((rel) => rel.missing).length;
  return (
    <>
      {(kind === "character" || kind === "lore") && (
        <CollapsibleSection
          title={
            kind === "lore"
              ? t("cards:provenanceSources")
              : missing
                ? t("cards:relationsWithMissing", { count: missing })
                : fields["data.relations"]
          }
          defaultOpen={Boolean(
            errors["data.relations"] || errors.sources || errors.provenance,
          )}
        >
          {kind === "character" ? (
            <div className={styles.formGroup}>
              {relations.map((row, index) => (
                <div className={styles.repeatRow} key={index}>
                  <ReferencePicker
                    project={project}
                    label={t("cards:relationTarget")}
                    id={string(row.entity_id)}
                    error={errors[`data.relations.${index}.entity_id`]}
                    missing={row.missing === true}
                    kinds={["character", "faction"]}
                    onChange={(id) =>
                      change(
                        "data.relations",
                        replaceRow(relations, index, {
                          entity_id: id,
                          missing: false,
                        }),
                      )
                    }
                  />
                  <CardText
                    label={t("cards:relationLabel")}
                    value={row.label ?? ""}
                    error={errors[`data.relations.${index}.label`]}
                    change={(label) =>
                      change(
                        "data.relations",
                        replaceRow(relations, index, { label }),
                      )
                    }
                  />
                  <QuietAction
                    type="button"
                    onClick={() =>
                      change(
                        "data.relations",
                        relations.filter((_, position) => position !== index),
                      )
                    }
                  >
                    {t("cards:remove")}
                  </QuietAction>
                </div>
              ))}
              <QuietAction
                type="button"
                disabled={relations.length >= 50}
                onClick={() =>
                  change("data.relations", [
                    ...relations,
                    { entity_id: null, label: "" },
                  ])
                }
              >
                {t("cards:addRelation")}
              </QuietAction>
            </div>
          ) : (
            <div className={styles.sourceFields}>
              <Field
                label={fields.provenance}
                error={errors.provenance}
                className={styles.field}
                control={(props) => (
                  <select
                    {...props}
                    value={string(get("provenance"))}
                    onChange={(event) =>
                      change("provenance", event.target.value || null)
                    }
                  >
                    <option value="">{t("cards:chooseProvenance")}</option>
                    {(
                      [
                        "historical",
                        "extrapolated",
                        "invented",
                        "artistic_licence",
                      ] as const
                    ).map((code) => (
                      <option value={code} key={code}>
                        {t(`common:codes.Provenance.${code}`)}
                      </option>
                    ))}
                  </select>
                )}
              />
              <RowEditor
                fields={[
                  { key: "title", label: t("cards:sourceTitle") },
                  { key: "locator", label: t("cards:locator") },
                  { key: "url", label: t("cards:url") },
                ]}
                values={sources}
                error={(index, key) => errors[`sources.${index}.${key}`]}
                addLabel={t("cards:addSource")}
                removeLabel={t("cards:remove")}
                add={() => {
                  if (sources.length < 20)
                    change("sources", [
                      ...sources,
                      { title: "", locator: "", url: "" },
                    ]);
                }}
                remove={(index) =>
                  change(
                    "sources",
                    sources.filter((_, pos) => pos !== index),
                  )
                }
                update={(index, key, value) =>
                  change(
                    "sources",
                    replaceRow(sources, index, { [key]: value }),
                  )
                }
              />
            </div>
          )}
        </CollapsibleSection>
      )}
      <CollapsibleSection
        title={fields["data.extra_fields"]}
        defaultOpen={Boolean(errors["data.extra_fields"])}
      >
        <RowEditor
          fields={[
            { key: "key", label: t("cards:extraName") },
            { key: "value", label: t("cards:extraValue") },
          ]}
          values={extra}
          addLabel={t("cards:addExtra")}
          removeLabel={t("cards:remove")}
          add={() => {
            if (extra.length < 30)
              change("data.extra_fields", [...extra, { key: "", value: "" }]);
          }}
          remove={(index) =>
            change(
              "data.extra_fields",
              extra.filter((_, pos) => pos !== index),
            )
          }
          update={(index, key, value) =>
            change(
              "data.extra_fields",
              replaceRow(extra, index, { [key]: value }),
            )
          }
        />
      </CollapsibleSection>
    </>
  );
}

export function CardFields(editor: Editor) {
  const { t } = useTranslation();
  const { project, kind, cardId, get, change, errors } = editor;
  const { fields, persona, hidden, byKind } = useCardLabels();
  const input = ({ path, label, long }: FieldEntry, limit?: number) => (
    <CardText
      key={path}
      label={label}
      long={long}
      value={get(path)}
      limit={limit}
      error={errors[path]}
      change={(value) => change(path, value)}
    />
  );
  return (
    <>
      <div className={styles.names}>
        {input(
          {
            path: "name",
            label: kind === "character" ? fields.name : t("cards:otherName"),
          },
          200,
        )}
        {input({ path: "aliases", label: fields.aliases })}
      </div>
      {input({ path: "summary", label: fields.summary })}
      {kind === "character" ? (
        <div className={styles.sides}>
          <section>
            <h2>{t("cards:publicSide")}</h2>
            {persona.map((field) => input(field))}
          </section>
          <section>
            <h2>{t("cards:hiddenSide")}</h2>
            {hidden.map((field) => input(field))}
            <p className={styles.sideNote}>{t("cards:hiddenHelp")}</p>
            <Details {...editor} />
          </section>
        </div>
      ) : (
        <section className={styles.formGroup}>
          {byKind[kind].map((field) =>
            input(field, kind === "lore" ? 8000 : undefined),
          )}
          {kind === "place" && (
            <ReferencePicker
              project={project}
              label={fields["data.parent_place_id"]}
              showLabel
              exclude={cardId}
              error={errors["data.parent_place_id"]}
              id={string(get("data.parent_place_id"))}
              missing={
                object(get("data.parent_place")).id ===
                get("data.parent_place_id")
              }
              kinds={["place"]}
              onChange={(id) => change("data.parent_place_id", id)}
            />
          )}
          {kind === "item" && (
            <ReferencePicker
              project={project}
              label={fields["data.initial_holder_id"]}
              showLabel
              error={errors["data.initial_holder_id"]}
              id={string(get("data.initial_holder_id"))}
              missing={
                object(get("data.initial_holder")).id ===
                get("data.initial_holder_id")
              }
              kinds={["character", "faction"]}
              onChange={(id) => change("data.initial_holder_id", id)}
            />
          )}
          {kind === "lore" && (
            <label className={styles.inline}>
              <input
                type="checkbox"
                checked={get("secret") === true}
                onChange={(event) => change("secret", event.target.checked)}
              />
              {fields.secret}
            </label>
          )}
          <Details {...editor} />
        </section>
      )}
    </>
  );
}
