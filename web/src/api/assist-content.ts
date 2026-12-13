import type { components } from "./schema";

type Schemas = components["schemas"];

export const assistContentSchemas = {
  arrange: { option: "Ordering" },
  bridge: { option: "OptionContent" },
  enrich_cast: { answer: "GapReading", option: "FigureContent" },
  flesh_out: { option: "FleshOutContent" },
  free_question: { answer: "Answer", option: "OptionContent" },
  ground_emotion: { option: "OptionContent" },
  import_outline: { option: "ImportedOutlineContent" },
  justify: { option: "JustifyContent" },
  scene_approaches: { option: "SceneApproach" },
  scene_continue: { answer: "SceneWriteRemarks" },
  scene_revise: { answer: "SceneWriteRemarks" },
  scene_write: { answer: "SceneWriteRemarks" },
  screenplay_adapt: { answer: "SceneWriteRemarks" },
  stress_test: { finding: "FindingContent" },
} as const satisfies Record<
  Schemas["ToolCode"],
  Partial<Record<Schemas["ItemKind"], keyof Schemas>>
>;

type ToolSchemas<T extends Schemas["ToolCode"]> =
  (typeof assistContentSchemas)[T];

export type AssistContent<
  T extends Schemas["ToolCode"],
  K extends keyof ToolSchemas<T>,
> = Schemas[Extract<ToolSchemas<T>[K], keyof Schemas>];
