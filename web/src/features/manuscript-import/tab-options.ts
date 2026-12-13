import type { ImportOptions } from "./api";

export function importOptionsKey(
  account: string,
  project: string,
  fileHash: string,
) {
  return `inkstage:manuscript-options:v1:${account}:${project}:${fileHash}`;
}

export async function importFileHash(file: File) {
  try {
    if (!crypto.subtle) return;
    const digest = new Uint8Array(
      await crypto.subtle.digest("SHA-256", await file.arrayBuffer()),
    );
    return Array.from(digest, (byte) =>
      byte.toString(16).padStart(2, "0"),
    ).join("");
  } catch {
    // The preview supplies the verified hash where local hashing is unavailable.
  }
}

export function readImportOptions(key: string): ImportOptions | undefined {
  try {
    const raw = window.sessionStorage.getItem(key);
    if (!raw) return;
    const options = JSON.parse(raw) as Partial<ImportOptions> | null;
    if (
      options?.rules &&
      options.entriesBySplit &&
      typeof options.after === "string"
    ) {
      return {
        encoding: options.encoding,
        rules: options.rules,
        entriesBySplit: options.entriesBySplit,
        after: options.after,
      };
    }
  } catch {
    // A missing or unreadable tab entry leaves the current selection usable.
  }
}

export function keepImportOptions(
  key: string,
  { encoding, rules, entriesBySplit, after }: ImportOptions,
) {
  try {
    // The File, preview sample and report stay out of browser storage.
    window.sessionStorage.setItem(
      key,
      JSON.stringify({ encoding, rules, entriesBySplit, after }),
    );
    return true;
  } catch {
    return false;
  }
}
