import { useEffect, useState } from "react";
import type { TFunction } from "i18next";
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
    for (const collection of [
      fields.entities,
      fields.outline_nodes,
      fields.scenes,
    ]) {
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
    // The server already imported the bundle; the receipt can omit names.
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
        {references.map(({ record, field, target }, index) => (
          <li key={record + field + target + index}>
            {droppedReferenceLabel(t, field, names.get(record))}
          </li>
        ))}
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
    data.dropped_references.map(({ record }) => record),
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

function droppedReferenceLabel(t: TFunction, field: string, record?: string) {
  if (!record) return t("projects:droppedUnnamed");
  const relation = /(?:^|\.)relations\.(\d+)\.entity_id$/u.exec(field);
  const card = /^entity_ids\.(\d+)$/u.exec(field);
  const cast = /^cast\.(\d+)\.character_id$/u.exec(field);
  const source = /^draft\.parent_ids\.(\d+)$/u.exec(field);
  if (relation)
    return t("projects:droppedRelation", {
      record,
      number: Number(relation[1]) + 1,
    });
  if (card)
    return t("projects:droppedCard", { record, number: Number(card[1]) + 1 });
  if (cast)
    return t("projects:droppedSceneCast", {
      record,
      number: Number(cast[1]) + 1,
    });
  if (source)
    return t("projects:droppedDraftSource", {
      record,
      number: Number(source[1]) + 1,
    });
  if (field.endsWith(".parent_place_id"))
    return t("projects:droppedLocation", { record });
  if (field.endsWith(".initial_holder_id"))
    return t("projects:droppedInitialHolder", { record });
  if (field === "parent_id") return t("projects:droppedParent", { record });
  if (field === "place_id") return t("projects:droppedScenePlace", { record });
  if (field === "brief.pov_id")
    return t("projects:droppedScenePov", { record });
  return t("projects:dropped", { record });
}
