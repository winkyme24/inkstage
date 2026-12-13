import { QuietAction } from "../../shared/Actions";
import { useEffect, useRef, useState } from "react";
import { useTranslation } from "react-i18next";
import { ApiError } from "../../api/errors";
import { Notice } from "../../shared/Notice";
import type {
  Draft,
  DraftScope,
  DraftStore,
  DraftValue,
} from "../../shared/draft-store";
import type { Change } from "./settings-data";

export function useEditorDraft<T extends DraftValue>(
  store: DraftStore,
  scope: DraftScope,
  initial: T,
  title: string,
) {
  const list = () => store.list(scope.accountId, scope) as Draft<Change<T>>[];
  const [base, setBase] = useState(initial);
  const [draft, setDraft] = useState(() =>
    list().find((entry) => entry.tabId === store.tabId),
  );
  const [others, setOthers] = useState(() =>
    list().filter((entry) => entry.tabId !== store.tabId),
  );
  const [stored, setStored] = useState(() => !draft || store.isStored(draft));
  const imported = useRef<Draft<Change<T>> | undefined>(undefined);
  const latestScope = useRef(scope);
  latestScope.current = scope;
  useEffect(() => {
    function refresh() {
      const current = latestScope.current;
      const entries = store.list(current.accountId, current) as Draft<
        Change<T>
      >[];
      setOthers(entries.filter((entry) => entry.tabId !== store.tabId));
    }
    window.addEventListener("storage", refresh);
    return () => window.removeEventListener("storage", refresh);
  }, [store]);

  function write(after: T, before = draft?.fields.before ?? base) {
    // The API has no revision. The draft carries its real starting values.
    const result = store.write<Change<T>>(scope, 0, title, { before, after });
    setDraft(result.draft);
    setStored(result.stored);
    return result.draft;
  }

  function open(other: Draft<Change<T>>) {
    const { before, after } = other.fields;
    if (before === undefined || after === undefined) return;
    imported.current = other;
    write(after, before);
  }

  function reset(value: T, saved: boolean) {
    if (draft) store.discard(draft);
    const adopted = imported.current;
    if (saved && adopted && store.discard(adopted)) {
      setOthers((entries) =>
        entries.filter((entry) => entry.version !== adopted.version),
      );
    }
    imported.current = undefined;
    setBase(value);
    setDraft(undefined);
    setStored(true);
  }

  return {
    value: draft?.fields.after ?? base,
    draft,
    others,
    stored,
    write,
    open,
    reset,
  };
}

export function DraftFeedback<T extends DraftValue>({
  editor,
  busy,
}: {
  editor: ReturnType<typeof useEditorDraft<T>>;
  busy?: boolean;
}) {
  const { t } = useTranslation();
  const [copyError, setCopyError] = useState(false);
  return (
    <>
      {!editor.stored && (
        <Notice
          tone="warning"
          action={
            <QuietAction
              type="button"
              onClick={() => {
                void navigator.clipboard
                  .writeText(JSON.stringify(editor.value, null, 2))
                  .then(
                    () => setCopyError(false),
                    () => setCopyError(true),
                  );
              }}
            >
              {t("drafts:copy")}
            </QuietAction>
          }
        >
          {t("project-settings:localDraftFailed")}
          {copyError && <p>{t("drafts:copyFailed")}</p>}
        </Notice>
      )}
      {!editor.draft &&
        editor.others.map((entry) => (
          <Notice
            key={entry.version}
            action={
              <QuietAction
                type="button"
                disabled={busy}
                onClick={() => editor.open(entry)}
              >
                {t("project-settings:openDraft")}
              </QuietAction>
            }
          >
            {t("project-settings:earlierDraft")}
          </Notice>
        ))}
    </>
  );
}

export function visibleError(error: unknown) {
  return error instanceof ApiError &&
    error.status !== 401 &&
    error.code !== "auth.password_change_required" &&
    error.code !== "auth.origin_not_allowed"
    ? error
    : undefined;
}

export function aborted(error: unknown) {
  return error instanceof DOMException && error.name === "AbortError";
}
