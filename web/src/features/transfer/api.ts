import type { Api } from "../../api/client";
import { ApiError } from "../../api/errors";
import type { operations } from "../../api/schema";

type ExportOperation =
  operations["download_api_projects__project_id__export_get"];
type ExportQuery = ExportOperation["parameters"]["query"];
export type Destination =
  | { scope: "project" }
  | { scope: "node"; node_id: string }
  | { scope: "entities"; entity_id: string[] };
export type ExportOptions =
  | (Destination & { format: ExportQuery["format"]; history?: boolean })
  | {
      scope: "scenes";
      scene_id: string[];
      format: "markdown";
      history?: never;
    };

const exportPath = "/api/projects/{project_id}/export";
const reviewExportPath = "/api/projects/{project_id}/reviews/{run_id}/export";
const exceedsHeader = "Inkstage-Import-Exceeds";
const maxImportBytes = 20 * 1024 * 1024;

function exportQuery(options: ExportOptions) {
  const query = new URLSearchParams({
    format: options.format,
    scope: options.scope,
  });
  if (options.history) query.set("history", "true");
  if (options.scope === "node") query.set("node_id", options.node_id);
  if (options.scope === "entities") {
    for (const id of options.entity_id) query.append("entity_id", id);
  }
  if (options.scope === "scenes") {
    for (const id of options.scene_id) query.append("scene_id", id);
  }
  return query;
}

async function ticketedQuery(
  api: Api,
  projectId: string,
  options: ExportOptions,
  signal?: AbortSignal,
) {
  const query = exportQuery(options);
  const { data } = await api.POST("/api/projects/{project_id}/export/ticket", {
    params: { path: { project_id: projectId } },
    body: { query: query.toString() },
    signal,
  });
  signal?.throwIfAborted();
  if (!data?.ticket) throw new Error("Missing download ticket");
  query.set("ticket", data.ticket);
  return query;
}

export async function requestBrowserDownload(
  api: Api,
  projectId: string,
  options: ExportOptions,
  signal?: AbortSignal,
) {
  const query = await ticketedQuery(api, projectId, options, signal);
  clickTicketedDownload(
    exportPath.replace("{project_id}", encodeURIComponent(projectId)),
    query.get("ticket")!,
    query,
  );
}

function clickTicketedDownload(
  path: string,
  ticket: string,
  query = new URLSearchParams(),
) {
  query.set("ticket", ticket);
  const link = document.createElement("a");
  link.href = path + "?" + query;
  link.download = "";
  link.setAttribute("referrerpolicy", "no-referrer");
  link.click();
}

async function reviewTicket(
  api: Api,
  path: { project_id: string; run_id: string },
  signal?: AbortSignal,
) {
  const { data } = await api.POST(
    "/api/projects/{project_id}/reviews/{run_id}/export/ticket",
    {
      params: { path },
      body: { query: "" },
      signal,
    },
  );
  signal?.throwIfAborted();
  if (!data?.ticket) throw new Error("Missing download ticket");
  return data.ticket;
}

export async function previewReviewMarkdown(
  api: Api,
  path: { project_id: string; run_id: string },
  signal: AbortSignal,
) {
  const ticket = await reviewTicket(api, path, signal);
  return (
    await api.GET(reviewExportPath, {
      params: { path },
      querySerializer: () => new URLSearchParams({ ticket }).toString(),
      parseAs: "text",
      signal,
    })
  ).data as string;
}

export async function downloadReviewMarkdown(
  api: Api,
  path: { project_id: string; run_id: string },
  signal?: AbortSignal,
) {
  const ticket = await reviewTicket(api, path, signal);
  clickTicketedDownload(
    reviewExportPath
      .replace("{project_id}", encodeURIComponent(path.project_id))
      .replace("{run_id}", encodeURIComponent(path.run_id)),
    ticket,
  );
}

async function requestExport(
  api: Api,
  projectId: string,
  query: ExportOptions,
  signal?: AbortSignal,
) {
  const ticket = await ticketedQuery(api, projectId, query, signal);
  return api.GET(exportPath, {
    params: { path: { project_id: projectId }, query },
    querySerializer: () => ticket.toString(),
    parseAs: "stream",
    signal,
  });
}

export async function inspectExport(
  api: Api,
  projectId: string,
  options: ExportOptions,
  signal: AbortSignal,
) {
  const { response } = await requestExport(api, projectId, options, signal);
  const header = response.headers.get(exceedsHeader);
  // The download is a separate browser request. Stop this response at the headers.
  void response.body?.cancel().catch(() => undefined);
  return header === null ? [] : header.split(",").map((field) => field.trim());
}

export class CopyExceedsImportLimit extends Error {}
export class CopyOutcomeUnknown extends Error {}

export async function copyProject(api: Api, projectId: string, name: string) {
  const { response } = await requestExport(api, projectId, {
    format: "bundle",
    scope: "project",
  });
  if (response.headers.has(exceedsHeader)) {
    void response.body?.cancel().catch(() => undefined);
    throw new CopyExceedsImportLimit();
  }
  if (!response.body) throw new Error("Missing bundle body");

  let bytes = 0;
  const bounded = response.body.pipeThrough(
    new TransformStream<Uint8Array, Uint8Array>({
      transform(chunk, controller) {
        bytes += chunk.byteLength;
        if (bytes > maxImportBytes) throw new CopyExceedsImportLimit();
        controller.enqueue(chunk);
      },
    }),
  );
  const file = await new Response(bounded).arrayBuffer();
  // The import contract describes an opaque JSON object. Write the original bytes.
  try {
    const { data } = await api.POST("/api/projects/import", {
      params: { query: { name } },
      headers: { "Content-Type": "application/json" },
      body: {},
      bodySerializer: () => file,
    });
    if (!data) throw new CopyOutcomeUnknown();
    return data;
  } catch (error) {
    if (
      error instanceof ApiError &&
      ["network", "unexpected"].includes(error.code)
    ) {
      throw new CopyOutcomeUnknown(error.message);
    }
    throw error;
  }
}

export function isSessionError(error: unknown) {
  return (
    error instanceof ApiError &&
    (error.code === "auth.authentication_required" ||
      error.code === "auth.password_change_required" ||
      error.code === "auth.origin_not_allowed")
  );
}
