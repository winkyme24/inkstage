import type { components } from "../../src/api/schema";

type Schema = components["schemas"];
export const instant = "2025-01-01T12:00:00Z";

export const tools: Schema["ToolOutput"][] = [
  {
    tool: "free_question",
    ready: true,
    tier: "strong",
    anchors: ["outline", "node", "span"],
  },
  { tool: "bridge", ready: true, tier: "strong", anchors: ["span"] },
  { tool: "justify", ready: true, tier: "strong", anchors: ["node"] },
  { tool: "ground_emotion", ready: false, tier: "strong", anchors: ["node"] },
  {
    tool: "stress_test",
    ready: true,
    tier: "strong",
    anchors: ["outline", "span"],
  },
  {
    tool: "enrich_cast",
    ready: true,
    tier: "strong",
    anchors: ["outline", "span"],
  },
  { tool: "flesh_out", ready: true, tier: "strong", anchors: ["node"] },
  { tool: "arrange", ready: true, tier: "strong", anchors: ["outline"] },
  {
    tool: "import_outline",
    ready: true,
    tier: "fast",
    anchors: ["outline", "span"],
  },
];

export const option: Schema["OptionContent"] = {
  title: "A bell in the mist",
  flavour: "surprise",
  nodes: [
    {
      title: "The evening bell",
      state: "rough",
      body: "A ferryman sounds the bell twice.",
      purpose: null,
      entity_ids: [],
      entity_names: [],
    },
  ],
  holds_because: "The tide hides the jetty before nightfall.",
  draws_on: ["The bell was used in the opening."],
  does: ["The ferry gets a clear signal."],
  sets_up: ["Someone else can answer the bell."],
  costs: "The watchman hears it too.",
  conflicts_with: ["The eastern bell was damaged earlier."],
};

export function item(
  runId: string,
  overrides: Partial<Schema["ItemOutput"]> = {},
): Schema["ItemOutput"] {
  return {
    id: runId + "-item",
    run_id: runId,
    kind: "option",
    content: option,
    note: null,
    agreement: null,
    position: 0,
    state: "open",
    unanchored: false,
    verification: null,
    finding_gap_created: false,
    finding_rule_created: false,
    updated_at: instant,
    ...overrides,
  };
}

export function runDetail(
  projectId: string,
  overrides: Partial<Schema["RunDetail"]> = {},
): Schema["RunDetail"] {
  const id = overrides.id ?? "sample-run";
  return {
    action_id: "sample-action",
    anchor: {},
    cost_usd: null,
    created_at: instant,
    updated_at: instant,
    finished_at: instant,
    entity_ids: [],
    error_code: null,
    error_message: null,
    id,
    independence: null,
    input: {},
    items: [item(id)],
    known_cost_usd: "0.004210003",
    manifest: {},
    options: {},
    partial: false,
    project_id: projectId,
    session_id: null,
    status: "succeeded",
    step: null,
    tool: "free_question",
    unknown_cost_calls: 1,
    unsettled_calls: 0,
    ...overrides,
  };
}
