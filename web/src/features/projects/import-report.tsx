import { useEffect, useState } from "react";
import { useTranslation } from "react-i18next";
import type { components } from "../../api/schema";
import { FormSection } from "../../shared/Fields";

type ImportResult = components["schemas"]["ImportResult"];
type References = ImportResult["dropped_references"];

export async function bundleLabels(file: File) {
  const names = new Map<string, string>();
  let projectName: string | undefined;
  try {
    const bundle: unknown = JSON.parse(await file.text());
    if (!bundle || typeof bundle !== "object") return { names };
    const fields = bundle as Record<string, unknown>;
    if (
      typeof fields.project === "object" &&
      fields.project &&
      "name" in fields.project &&
      typeof fields.project.name === "string"
    )
      projectName = fields.project.name;
    for (const collection of [fields.entities, fields.outline_nodes]) {
      if (!Array.isArray(collection)) continue;
      for (const record of collection) {
        if (
          !record ||
          typeof record !== "object" ||
          typeof record.id !== "string"
        )
          continue;
        const name = record.name ?? record.title;
        if (typeof name === "string") names.set(record.id, name);
      }
    }
  } catch {
    // The server already imported the bundle; reference IDs still identify omissions.
  }
  return { names, projectName };
}

export function DroppedReferences({
  references,
  names,
}: {
  references: References;
  names: Map<string, string>;
}) {
  const { t } = useTranslation();
  return references.length ? (
    <FormSection title={t("projects:droppedTitle")}>
      <ul>
        {references.map(({ record, field, target }, index) => {
          const values = {
            record: names.get(record) ?? record.slice(0, 8),
            field,
            target: names.get(target) ?? target.slice(0, 8),
          };
          const relation = /(?:^|\.)relations\.(\d+)\.entity_id$/u.exec(field);
          const card = /^entity_ids\.(\d+)$/u.exec(field);
          const message = relation
            ? t("projects:droppedRelation", {
                ...values,
                number: Number(relation[1]) + 1,
              })
            : card
              ? t("projects:droppedCard", {
                  ...values,
                  number: Number(card[1]) + 1,
                })
              : field.endsWith(".parent_place_id")
                ? t("projects:droppedLocation", values)
                : field === "parent_id"
                  ? t("projects:droppedParent", values)
                  : t("projects:dropped", values);
          return <li key={record + field + target + index}>{message}</li>;
        })}
      </ul>
    </FormSection>
  ) : null;
}

let pending:
  | {
      projectId: string;
      references: References;
      names: Map<string, string>;
    }
  | undefined;

export async function rememberDroppedReferences(
  data: ImportResult,
  file: File,
) {
  if (!data.dropped_references.length) return;
  const { names } = await bundleLabels(file);
  const referenced = new Set(
    data.dropped_references.flatMap(({ record, target }) => [record, target]),
  );
  pending = {
    projectId: data.project_id,
    references: data.dropped_references,
    names: new Map([...names].filter(([id]) => referenced.has(id))),
  };
}

export function ImportedProjectNotice({ projectId }: { projectId: string }) {
  const [report] = useState(() =>
    pending?.projectId === projectId ? pending : undefined,
  );
  useEffect(() => {
    if (report && pending === report) pending = undefined;
  }, [report]);
  return (
    report && (
      <DroppedReferences references={report.references} names={report.names} />
    )
  );
}
