import type { components } from "./schema";

type Schemas = components["schemas"];

// G2 publishes this path when the real-server integration lands.
export interface Meta {
  version: string;
  setup_required: boolean;
  public_url: string | null;
  supported_locales: string[];
  default_locale: string;
}

export interface MetaPath {
  "/api/meta": {
    get: { responses: { 200: { content: { "application/json": Meta } } } };
  };
}

// Remove these interim response types when G5a publishes the response schemas.
export type EntitySnapshot = Required<Schemas["EntityContent"]>;

export interface EntityOutput extends EntitySnapshot {
  id: string;
  project_id: string;
  revision: number;
  created_at: string;
  updated_at: string;
}

export interface EntityRevision {
  revision: number;
  note: string | null;
  created_at: string;
}

export interface EntityRevisionDetail extends EntityRevision {
  snapshot: EntitySnapshot;
}

interface CostSummary {
  call_count: number;
  cost_usd: string | null;
  known_cost_usd: string;
  unknown_cost_calls: number;
}

export interface UsageAction extends CostSummary {
  id: string;
  project_id: string | null;
  type: string;
  status: "running" | "succeeded" | "failed" | "interrupted";
  created_at: string;
  finished_at: string | null;
}

interface UsageLine {
  unit: "token_in" | "token_cache_write" | "token_cache_read" | "token_out";
  quantity: number;
  unit_price_per_million: string | null;
  cost_usd: string | null;
}

interface UsageCall {
  id: string;
  action_id: string;
  project_id: string | null;
  provider: string;
  model: string;
  credential_id: string;
  role: string | null;
  streamed: boolean;
  attempt: number;
  status: "ok" | "error" | "aborted";
  error_class: string | null;
  latency_ms: number;
  provider_request_id: string | null;
  created_at: string;
  token_reasoning: number | null;
  cost_usd: string | null;
  usage_reported: boolean;
  usage: UsageLine[];
}

export interface UsageActionDetail extends UsageAction {
  calls: UsageCall[];
}

export interface MonthlyUsage {
  month: string;
  credentials: (CostSummary & { credential_id: string })[];
  models: (CostSummary & { provider: string; model: string })[];
}

export interface PlaygroundOutput {
  text: string;
  stop_reason: "end" | "max_tokens" | "stop" | "refusal";
  usage: Record<UsageLine["unit"] | "token_reasoning", number | null> | null;
  cost_usd: string | null;
  action_id: string;
  call_id: string;
}

export type PlaygroundDone = Omit<PlaygroundOutput, "text">;

interface ProposedNode {
  title: string;
  body: string | null;
  purpose: string | null;
  state: Schemas["State"];
  entity_names: string[];
  entity_ids: string[];
}

interface AssistOption {
  title: string;
  flavour: "expected" | "surprise";
  nodes: ProposedNode[];
  holds_because: string;
  draws_on: string[];
  does: string[];
  sets_up: string[];
  costs: string;
  conflicts_with: string[];
}

interface AssistAnswer {
  text: string;
}

interface JustifyOption extends AssistOption {
  why_it_happens: string;
  why_it_lasts: string;
  cause_kind:
    | "outside_constraint"
    | "own_choice"
    | "false_belief"
    | "changed_identity"
    | "duty"
    | "other";
}

interface FigureOption extends AssistOption {
  name: string;
  kind: "character" | "faction";
  who: string;
  wants: string;
  own_logic: string;
  methods: string;
  line: string;
  not_a_mask: string;
  ties: { name: string; how: string }[];
  enters_at: string | null;
  scale: "one_arc" | "recurring";
  cards: EntitySnapshot[];
}

interface OutlineFinding {
  check: Schemas["ReviewCheck"] | "thread" | "earned";
  severity: "hard" | "soft" | "minor";
  problem: string;
  suggestion: string | null;
  node_ids: string[];
}

interface Ordering {
  title: string;
  moves: Schemas["Move"][];
  leftover: { node_id: string; reason: string }[];
  ideas: { idea_id: string; after_id: string | null; reason: string }[];
  holds_because: string;
  costs: string;
}

interface ImportedNode extends Required<Omit<Schemas["BulkNode"], "children">> {
  children: ImportedNode[];
}

// The parent run's tool distinguishes formats that share the same item kind.
export interface AssistContentByTool {
  free_question: AssistAnswer | AssistOption;
  bridge: AssistOption;
  justify: JustifyOption;
  ground_emotion: AssistOption;
  enrich_cast: AssistAnswer | FigureOption;
  stress_test: OutlineFinding;
  flesh_out: AssistOption;
  arrange: Ordering;
  import_outline: { nodes: ImportedNode[] };
}
