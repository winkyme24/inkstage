import { useId, useRef, useState } from "react";
import type { FormEvent } from "react";
import { useTranslation } from "react-i18next";
import { ApiError, fieldErrors } from "../../api/errors";
import { PrimaryAction, QuietAction } from "../../shared/Actions";
import { ConfirmDialog, Dialog } from "../../shared/Dialog";
import { Field } from "../../shared/Fields";
import { Notice } from "../../shared/Notice";
import { useApi } from "../../shell/api-context";
import { addNode, cleanText } from "./outline-data";
import type { Placement } from "./structure";

export function CreateNodeDialog({
  project,
  placement,
  unplaced,
  close,
  refresh,
  complete,
  restoreFocus,
}: {
  project: string;
  placement?: Placement;
  unplaced?: boolean;
  close: () => void;
  refresh: () => Promise<void>;
  complete: (id: string) => void;
  restoreFocus: () => HTMLElement | null | undefined;
}) {
  const { t, i18n } = useTranslation();
  const api = useApi();
  const form = useId();
  const input = useRef<HTMLInputElement>(null);
  const composing = useRef(false);
  const submitting = useRef(false);
  const [title, setTitle] = useState("");
  const [busy, setBusy] = useState(false);
  const [missing, setMissing] = useState(false);
  const [failure, setFailure] = useState<ApiError>();
  const [discard, setDiscard] = useState(false);
  const titleError = missing
    ? t("outline:titleRequired")
    : failure && fieldErrors(failure, i18n, ["title"]).title;

  function requestClose() {
    if (submitting.current) return;
    if (title) setDiscard(true);
    else close();
  }

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (composing.current || submitting.current) return;
    if (!title.trim()) {
      setMissing(true);
      input.current?.focus();
      return;
    }
    submitting.current = true;
    setBusy(true);
    setFailure(undefined);
    try {
      const node = await addNode(api, project, { title }, unplaced, placement);
      await refresh();
      complete(node.id);
    } catch (error) {
      if (error instanceof DOMException && error.name === "AbortError") return;
      const issue =
        error instanceof ApiError
          ? error
          : new ApiError(0, "unexpected", t("errors:writeOutcomeUnknown"));
      if (isSessionFailure(issue)) return;
      setFailure(issue);
      if (["network", "unexpected"].includes(issue.code)) await refresh();
      input.current?.focus();
    } finally {
      submitting.current = false;
      setBusy(false);
    }
  }

  return (
    <>
      <Dialog
        open
        title={t("outline:newNode")}
        busy={busy}
        initialFocus={input}
        restoreFocus={restoreFocus}
        onOpenChange={(open) => {
          if (!open) requestClose();
        }}
        actions={
          <>
            <QuietAction disabled={busy} onClick={requestClose}>
              {t("patterns:cancel")}
            </QuietAction>
            <PrimaryAction
              type="submit"
              form={form}
              aria-disabled={busy || undefined}
            >
              {busy ? t("patterns:saving") : t("outline:add")}
            </PrimaryAction>
          </>
        }
      >
        <form
          id={form}
          onSubmit={(event) => void submit(event)}
          onCompositionStart={() => {
            composing.current = true;
          }}
          onCompositionEnd={() => {
            composing.current = false;
          }}
          onKeyDown={(event) => {
            if (
              event.key === "Enter" &&
              (composing.current ||
                event.nativeEvent.isComposing ||
                event.keyCode === 229)
            )
              event.preventDefault();
          }}
        >
          <Field
            label={t("outline:title")}
            error={titleError}
            control={(props) => (
              <input
                {...props}
                ref={input}
                value={title}
                readOnly={busy}
                onChange={(event) => {
                  setTitle(cleanText(event.currentTarget.value));
                  setMissing(false);
                  setFailure(undefined);
                }}
              />
            )}
          />
          {failure && !titleError && (
            <Notice tone="warning">{failure.message}</Notice>
          )}
        </form>
      </Dialog>
      {discard && (
        <ConfirmDialog
          open
          title={t("outline:discardNewTitle")}
          confirmLabel={t("outline:discardDraft")}
          destructive
          onOpenChange={(open) => {
            if (!open) setDiscard(false);
          }}
          onConfirm={close}
        />
      )}
    </>
  );
}

function isSessionFailure(error: ApiError) {
  return [
    "auth.authentication_required",
    "auth.password_change_required",
    "auth.origin_not_allowed",
  ].includes(error.code);
}
