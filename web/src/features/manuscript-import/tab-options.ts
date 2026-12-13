import type { ImportOptions } from "./api";

function prefix(account: string, project: string) {
  return `inkstage:manuscript-options:v1:${account}:${project}:`;
}

export function importOptionsKey(
  account: string,
  project: string,
  fileHash: string,
) {
  return prefix(account, project) + fileHash;
}

export class ImportFileChanged extends Error {}

export async function readImportFile(file: File, expectedHash?: string) {
  let bytes: ArrayBuffer;
  try {
    bytes = await file.arrayBuffer();
  } catch {
    throw new ImportFileChanged();
  }
  let hash: string | undefined;
  try {
    if (crypto.subtle) {
      const digest = new Uint8Array(
        await crypto.subtle.digest("SHA-256", bytes),
      );
      hash = Array.from(digest, (byte) =>
        byte.toString(16).padStart(2, "0"),
      ).join("");
    }
  } catch {
    // The preview supplies the verified hash where local hashing is unavailable.
  }
  if (
    bytes.byteLength !== file.size ||
    (expectedHash && hash && expectedHash !== hash)
  )
    throw new ImportFileChanged();
  return { file: new File([bytes], file.name, { type: file.type }), hash };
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
        headingsByEncoding: options.headingsByEncoding,
        headingDraft: options.headingDraft,
        after: options.after,
      };
    }
  } catch {
    // A missing or unreadable tab entry leaves the current selection usable.
  }
}

export function keepImportOptions(
  key: string,
  {
    encoding,
    rules,
    entriesBySplit,
    headingsByEncoding,
    headingDraft,
    after,
  }: ImportOptions,
) {
  try {
    // The File, preview sample and report stay out of browser storage.
    window.sessionStorage.setItem(
      key,
      JSON.stringify({
        encoding,
        rules,
        entriesBySplit,
        headingsByEncoding,
        headingDraft,
        after,
      }),
    );
    return true;
  } catch {
    return false;
  }
}

export function readPendingImport(key: string): string | undefined {
  try {
    return window.sessionStorage.getItem(`${key}:confirmation`) ?? undefined;
  } catch {
    // The current wizard also holds the pending confirmation in memory.
  }
}

export function storePendingImport(key: string, importId?: string) {
  try {
    if (importId)
      window.sessionStorage.setItem(`${key}:confirmation`, importId);
    else window.sessionStorage.removeItem(`${key}:confirmation`);
    return true;
  } catch {
    // The report and file are never persisted with confirmation metadata.
    return false;
  }
}

export function clearRemovedImport(
  account: string,
  project: string,
  importId: string,
) {
  try {
    const suffix = ":confirmation";
    const scope = prefix(account, project);
    for (const key of Object.keys(window.sessionStorage)) {
      if (!key.startsWith(scope) || !key.endsWith(suffix)) continue;
      const base = key.slice(0, -suffix.length);
      if (readPendingImport(base) === importId) storePendingImport(base);
    }
  } catch {
    // An unavailable tab store cannot be cleaned until it is accessible again.
  }
}
