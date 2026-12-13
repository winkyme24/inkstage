import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useEffect, useRef, useState } from "react";
import { useTranslation } from "react-i18next";
import { Link } from "react-router";
import { ApiError, fieldErrors } from "../../api/errors";
import { CardPicker } from "../../shared/CardPicker";
import type { CardPickerSelection } from "../../shared/CardPicker";
import { ConfirmDialog } from "../../shared/Dialog";
import { Field } from "../../shared/Fields";
import { Notice } from "../../shared/Notice";
import { useApi } from "../../shell/api-context";
import { useSignedInUser } from "../../shell/user-context";
import { selectionAnchor } from "../outline/selection";
import type { OutlineSelection } from "../outline/selection";
import { assistCardKeys, runKeys } from "./keys";
import type { Run, RunCreate, Tool } from "./queries";
import { rememberRunProject } from "./RunningHelp";
import { useHelpDraft } from "./useHelpDraft";
import styles from "./Help.module.css";

type Input = {
  text: string;
  question: string;
  need: string;
  purpose: string;
  note: string;
  wantOptions: boolean;
  autoContext: boolean;
  cards: CardPickerSelection[];
};

const cardPageSize = 12;

export function ChooseCards({
  projectId,
  selected,
  change,
}: {
  projectId: string;
  selected: CardPickerSelection[];
  change: (cards: CardPickerSelection[]) => void;
}) {
  const { t } = useTranslation();
  const api = useApi();
  const [search, setSearch] = useState("");
  const [page, setPage] = useState(1);
  const results = useQuery({
    queryKey: assistCardKeys.search(projectId, search, page),
    queryFn: async ({ signal }) =>
      (
        await api.GET("/api/projects/{project_id}/entities", {
          params: {
            path: { project_id: projectId },
            query: {
              q: search || undefined,
              offset: (page - 1) * cardPageSize,
              limit: cardPageSize + 1,
            },
          },
          signal,
        })
      ).data ?? [],
  });
  return (
    <CardPicker
      label={t("assist:cards")}
      query={search}
      onQueryChange={(query) => {
        setSearch(query);
        setPage(1);
      }}
      results={results.data?.slice(0, cardPageSize) ?? []}
      selected={selected}
      onSelectionChange={change}
      maxSelections={30}
      state={
        results.isPending
          ? "loading"
          : results.isFetching
            ? "refreshing"
            : "ready"
      }
      error={
        results.error
          ? {
              message: results.error.message,
              retry: () => void results.refetch(),
            }
          : undefined
      }
      paging={{
        page,
        onPrevious: page > 1 ? () => setPage(page - 1) : undefined,
        onNext:
          (results.data?.length ?? 0) > cardPageSize
            ? () => setPage(page + 1)
            : undefined,
      }}
    />
  );
}

export function StartTool({
  tool,
  selection,
  reason,
  projectId,
  previous,
  draftSource,
  onStart,
  onCancel,
  onHistory,
}: {
  tool: Tool;
  selection: OutlineSelection;
  reason?: string;
  projectId: string;
  previous?: RunCreate["input"];
  draftSource?: string;
  onStart: (run: Run) => void;
  onCancel: () => void;
  onHistory: () => void;
}) {
  const { t, i18n } = useTranslation();
  const user = useSignedInUser();
  const api = useApi();
  const cache = useQueryClient();
  const anchor = selectionAnchor(selection);
  const draft = useHelpDraft<Input>(
    {
      accountId: user.id,
      projectId,
      resource: "assist-start",
      resourceId:
        tool.tool +
        ":" +
        JSON.stringify(anchor) +
        (draftSource ? ":" + draftSource : ""),
    },
    t(`common:codes.ToolCode.${tool.tool}`),
  );
  const [busy, setBusy] = useState(false);
  const [cardsOpen, setCardsOpen] = useState(false);
  const [confirm, setConfirm] = useState(false);
  const [error, setError] = useState<ApiError>();
  const [missing, setMissing] = useState(false);
  const pending = useRef(false);
  const mounted = useRef(false);
  useEffect(() => {
    mounted.current = true;
    return () => {
      mounted.current = false;
    };
  }, []);
  const errors = error
    ? fieldErrors(error, i18n, [
        "question",
        "need",
        "purpose",
        "note",
        "entity_ids",
        "anchor",
        "anchor.node_id",
        "anchor.parent_id",
        "anchor.after_id",
        "anchor.before_id",
      ])
    : {};
  const placeErrors = Object.entries(errors)
    .filter(([field]) => field.startsWith("anchor"))
    .map(([, message]) => message);
  const priorText = (name: string) =>
    typeof previous?.[name] === "string" ? previous[name] : "";
  const value = (name: "question" | "need" | "purpose" | "note" | "text") =>
    draft.fields[name] ?? priorText(name);
  const unknown =
    error?.code === "network" ||
    error?.code === "unexpected" ||
    draft.retryRequired;
  const question = tool.tool === "free_question";
  const justify = tool.tool === "justify";
  const importing = tool.tool === "import_outline";
  const textLength = Array.from(value("text")).length;
  const keyNeeded =
    !tool.ready ||
    error?.code === "ai.no_credential_for_tier" ||
    error?.code === "ai.no_usable_credentials";

  async function start() {
    if (pending.current || !draft.ready || reason) return;
    if (
      (question && !value("question").trim()) ||
      (justify && !value("need").trim()) ||
      (importing && (!value("text").trim() || textLength > 30_000))
    ) {
      setMissing(true);
      return;
    }
    setError(undefined);
    pending.current = true;
    setBusy(true);
    let started: Run | undefined;
    try {
      if (!draft.changed)
        draft.change({
          question: value("question"),
          need: value("need"),
          purpose: value("purpose"),
          note: value("note"),
          text: value("text"),
          wantOptions: previous?.want_options === true,
        });
      await draft.save(async (fields) => {
        const input: RunCreate["input"] = question
          ? {
              question: fields.question ?? priorText("question"),
              want_options:
                fields.wantOptions ?? previous?.want_options === true,
            }
          : justify
            ? {
                need: fields.need ?? priorText("need"),
                purpose: (fields.purpose ?? priorText("purpose")) || null,
              }
            : importing
              ? { text: fields.text ?? priorText("text") }
              : { note: (fields.note ?? priorText("note")) || null };
        const { data } = await api.POST(
          "/api/projects/{project_id}/assist/runs",
          {
            params: { path: { project_id: projectId } },
            body: {
              tool: tool.tool,
              anchor,
              input,
              options: {
                auto_context: fields.autoContext ?? true,
                second_review: false,
              },
              entity_ids: fields.cards?.map(({ id }) => id) ?? [],
            },
          },
        );
        if (!data?.id)
          throw new ApiError(
            202,
            "unexpected",
            t("errors:writeOutcomeUnknown"),
          );
        started = data;
        cache.setQueryData(runKeys.detail(projectId, data.id), data);
      });
      if (started) {
        rememberRunProject(user.id, projectId, true);
        void cache.invalidateQueries({ queryKey: runKeys.all(projectId) });
        if (mounted.current) onStart(started);
      }
    } catch (failure) {
      if (failure instanceof DOMException && failure.name === "AbortError")
        return;
      setError(
        failure instanceof ApiError
          ? failure
          : new ApiError(0, "unexpected", t("errors:writeOutcomeUnknown")),
      );
      void cache.invalidateQueries({ queryKey: runKeys.all(projectId) });
    } finally {
      pending.current = false;
      setBusy(false);
    }
  }

  function textField(
    name: "question" | "need" | "purpose" | "note",
    label: string,
    length: number,
    required = false,
  ) {
    return (
      <Field
        label={label}
        error={
          errors[name] ??
          (missing && required ? t("assist:required") : undefined)
        }
        control={(props) => (
          <textarea
            {...props}
            required={required}
            rows={name === "question" ? 5 : 2}
            maxLength={length}
            value={value(name)}
            onChange={(event) => {
              draft.change({ [name]: event.target.value });
              setMissing(false);
              setError(undefined);
            }}
          />
        )}
      />
    );
  }

  if (reason)
    return (
      <Notice tone="warning">
        {reason} {keyNeeded && <Link to="/me/keys">{t("assist:keys")}</Link>}
      </Notice>
    );
  return (
    <form className={styles.form} onSubmit={(event) => event.preventDefault()}>
      <fieldset className={styles.fieldset} disabled={busy || !draft.ready}>
        {question ? (
          <>
            {textField("question", t("assist:question"), 4000, true)}
            <label>
              <input
                type="checkbox"
                checked={
                  draft.fields.wantOptions ?? previous?.want_options === true
                }
                onChange={(event) =>
                  draft.change({ wantOptions: event.target.checked })
                }
              />{" "}
              {t("assist:wantOptions")}
            </label>
          </>
        ) : justify ? (
          <>
            {textField("need", t("assist:need"), 2000, true)}
            {textField("purpose", t("assist:purpose"), 2000)}
          </>
        ) : importing ? (
          <Field
            label={t("assist:pasteOutline")}
            hint={`${t("assist:importOutlineHelp")} ${t("assist:pasteCount", { count: textLength })}`}
            error={
              textLength > 30_000
                ? t("assist:pasteTooLong")
                : missing
                  ? t("assist:required")
                  : undefined
            }
            control={(props) => (
              <textarea
                {...props}
                required
                rows={8}
                value={value("text")}
                onChange={(event) => {
                  draft.change({ text: event.target.value });
                  setMissing(false);
                  setError(undefined);
                }}
              />
            )}
          />
        ) : (
          textField("note", t("assist:instructions"), 2000)
        )}
        <details
          className={styles.cardDisclosure}
          onToggle={(event) => setCardsOpen(event.currentTarget.open)}
        >
          <summary>
            <span aria-hidden="true">{cardsOpen ? "−" : "＋"}</span>{" "}
            {t("assist:cards")}
          </summary>
          <label>
            <input
              type="checkbox"
              checked={draft.fields.autoContext ?? true}
              onChange={(event) =>
                draft.change({ autoContext: event.target.checked })
              }
            />{" "}
            {t("assist:autoContext")}
          </label>
          {cardsOpen && (
            <ChooseCards
              projectId={projectId}
              selected={draft.fields.cards ?? []}
              change={(cards) => draft.change({ cards })}
            />
          )}
          {errors.entity_ids && (
            <Notice tone="warning">{errors.entity_ids}</Notice>
          )}
        </details>
      </fieldset>
      {importing && textLength > 12_000 && textLength <= 30_000 && (
        <Notice>{t("assist:pasteLong")}</Notice>
      )}
      <p className={styles.metadata}>
        {t(`common:codes.Tier.${tool.tier}`)} · {t("assist:costAfter")}
      </p>
      {!draft.stored && (
        <Notice tone="warning">{t("assist:storageFailed")}</Notice>
      )}
      {draft.other && (
        <p>
          {t("assist:otherDraft")}{" "}
          <button
            type="button"
            className={styles.quiet}
            onClick={draft.recover}
          >
            {t("assist:recover")}
          </button>
        </p>
      )}
      {error && !Object.values(errors).some(Boolean) && (
        <Notice tone="warning">{error.message}</Notice>
      )}
      {placeErrors.length > 0 && (
        <Notice tone="warning">{[...new Set(placeErrors)].join(" ")}</Notice>
      )}
      {keyNeeded && <Link to="/me/keys">{t("assist:keys")}</Link>}
      {unknown && (
        <Notice tone="warning">
          {t("assist:checkHistory")}{" "}
          <button type="button" className={styles.quiet} onClick={onHistory}>
            {t("assist:history")}
          </button>
        </Notice>
      )}
      <div className={styles.actions}>
        {draft.changed && (
          <button
            type="button"
            className={styles.quiet}
            disabled={busy}
            onClick={() => setConfirm(true)}
          >
            {t("assist:discard")}
          </button>
        )}
        <button type="button" className={styles.quiet} onClick={onCancel}>
          {t("patterns:cancel")}
        </button>
        <button
          type="button"
          className={styles.primary}
          disabled={!draft.ready || busy || (importing && textLength > 30_000)}
          onClick={() => void start()}
        >
          {busy ? t("assist:starting") : t("assist:start")}
        </button>
      </div>
      {confirm && (
        <ConfirmDialog
          open
          title={t("assist:discard")}
          description={t("assist:discardHelp")}
          onOpenChange={(open) => {
            if (!open) setConfirm(false);
          }}
          confirmLabel={t("assist:discard")}
          destructive
          onConfirm={() => {
            draft.discard();
            setConfirm(false);
          }}
        />
      )}
    </form>
  );
}
