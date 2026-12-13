import {
  keepPreviousData,
  useQuery,
  useQueryClient,
} from "@tanstack/react-query";
import { useRef, useState } from "react";
import {
  useLocation,
  useNavigate,
  useParams,
  useSearchParams,
} from "react-router";
import { useTranslation } from "react-i18next";
import { ApiError } from "../../api/errors";
import { useApi } from "../../shell/api-context";
import { registerNavigation } from "../../shell/navigation";
import { useNotify } from "../../shell/notifications";
import { registerShellRoute } from "../../shell/routes";
import { useSignedInUser } from "../../shell/user-context";
import { AccountPage } from "../../shared/ScreenLayout";
import { DataTable, Pagination } from "../../shared/Collection";
import { ConfirmDialog, Dialog } from "../../shared/Dialog";
import { Notice } from "../../shared/Notice";
import { EmptyState, ErrorState } from "../../shared/RegionStates";
import { WarningMark } from "../../shared/WarningMark";
import { CredentialForm } from "./CredentialForm";
import { credentialKeys } from "./keys";
import { apiMessage } from "./model";
import type { Credential } from "./model";
import { TierName } from "./Results";
import styles from "./keys.module.css";

const route = "/me/keys";
const pageSize = 20;
registerShellRoute({ path: route + "/:credential?", Component: KeysScreen });
registerNavigation({
  id: "keys",
  area: "account",
  route,
  order: 20,
  labelKey: "keys:title",
});

function KeysScreen() {
  const { t, i18n } = useTranslation();
  const api = useApi();
  const notify = useNotify();
  const { id: userId } = useSignedInUser();
  const queryClient = useQueryClient();
  const navigate = useNavigate();
  const location = useLocation();
  const { credential } = useParams();
  const [params, setParams] = useSearchParams();
  const requestedPage = Number(params.get("page"));
  const page =
    Number.isSafeInteger(requestedPage) &&
    requestedPage > 0 &&
    requestedPage <= 100_000_000
      ? requestedPage
      : 1;
  const offset = (page - 1) * pageSize;
  const list = useQuery({
    queryKey: credentialKeys.page(userId, offset),
    queryFn: async ({ signal }) => {
      const { data } = await api.GET("/api/me/credentials", {
        params: { query: { offset, limit: pageSize + 1 } },
        signal,
      });
      return data!;
    },
    placeholderData: keepPreviousData,
  });
  const [adding, setAdding] = useState(false);
  const [busy, setBusy] = useState(false);
  const [revoking, setRevoking] = useState<Credential>();
  const [revokeError, setRevokeError] = useState<string>();
  const [revoked, setRevoked] = useState(false);
  const addButton = useRef<HTMLButtonElement>(null);
  const presets = useQuery({
    queryKey: credentialKeys.presets(userId, i18n.language),
    enabled: adding,
    queryFn: async ({ signal }) => {
      const { data } = await api.GET("/api/model-presets", { signal });
      return data!;
    },
  });
  const rows = list.data?.slice(0, pageSize) ?? [];
  const selected = rows.find((row) => row.id === credential);
  const replacing = params.get("action") === "replace";
  const editOpen = adding || selected !== undefined;

  function refresh() {
    void queryClient.invalidateQueries({
      queryKey: credentialKeys.scope(userId),
    });
  }

  function closeForm() {
    if (adding) {
      setAdding(false);
      return;
    }
    const search = new URLSearchParams(params);
    search.delete("action");
    void navigate(
      { pathname: route, search: search.toString() },
      { replace: true },
    );
  }

  function edit(row: Credential, replace: boolean) {
    const search = new URLSearchParams(location.search);
    if (replace) search.set("action", "replace");
    else search.delete("action");
    void navigate({
      pathname: route + "/" + row.id,
      search: search.toString(),
    });
  }

  function turnPage(target: number) {
    if (target === 1) setParams({});
    else setParams({ page: String(target) });
  }

  async function revoke() {
    if (!revoking) return false;
    setRevokeError(undefined);
    try {
      await api.DELETE("/api/me/credentials/{identifier}", {
        params: { path: { identifier: revoking.id } },
      });
      setRevoking(undefined);
      setRevoked(true);
      if (rows.length === 1 && page > 1) turnPage(page - 1);
      refresh();
      requestAnimationFrame(() => addButton.current?.focus());
    } catch (error) {
      setRevokeError(apiMessage(error));
      return false;
    }
  }

  function money(value: string | null) {
    return value === null
      ? t("keys:noCap")
      : t("keys:dollars", { amount: value });
  }

  return (
    <AccountPage
      compact
      title={t("keys:title")}
      actions={
        <button
          type="button"
          className={styles.primary}
          ref={addButton}
          onClick={() => setAdding(true)}
        >
          {t("keys:add")}
        </button>
      }
    >
      <p className={styles.intro}>{t("keys:storage")}</p>
      {revoked && <Notice tone="success">{t("keys:revoked")}</Notice>}
      {list.error && (
        <ErrorState
          heading="h2"
          message={apiMessage(list.error) ?? t("errors:unexpected")}
          retry={() => void list.refetch()}
        />
      )}
      {credential && !selected && list.isSuccess && !list.isPlaceholderData && (
        <ErrorState heading="h2" message={t("keys:missing")}>
          <button type="button" onClick={closeForm}>
            {t("keys:back")}
          </button>
        </ErrorState>
      )}
      {(!list.error || rows.length > 0) &&
        (list.isSuccess && !rows.length ? (
          <EmptyState
            heading="h2"
            title={t("keys:empty")}
            description={t("keys:emptyHelp")}
          />
        ) : (
          <DataTable
            compact
            hideCaption
            caption={t("keys:title")}
            rows={rows}
            rowId={(row) => row.id}
            state={
              list.isPending
                ? "loading"
                : list.isFetching
                  ? "refreshing"
                  : "ready"
            }
            columns={[
              {
                id: "label",
                label: t("keys:labelProvider"),
                kind: "rowHeader",
                widthPercent: 32,
                cell: (row) => (
                  <div className={styles.identity}>
                    <strong>{row.label}</strong> <bdi>{row.masked_key}</bdi>
                    <small>{t(`common:codes.Provider.${row.provider}`)}</small>
                    {row.base_url && (
                      <small>
                        <bdi>{row.base_url}</bdi>
                      </small>
                    )}
                  </div>
                ),
              },
              {
                id: "models",
                label: t("keys:models"),
                widthPercent: 24,
                cell: (row) => (
                  <ul className={styles.modelList}>
                    <li>
                      <TierName tier="text.fast" /> ·{" "}
                      {row.tier_models?.["text.fast"] || t("keys:noModel")}
                    </li>
                    <li>
                      <TierName tier="text.strong" /> ·{" "}
                      {row.tier_models?.["text.strong"] || t("keys:noModel")}
                    </li>
                  </ul>
                ),
              },
              {
                id: "priority",
                label: t("keys:priority"),
                widthPercent: 7,
                kind: "number",
                cell: (row) =>
                  new Intl.NumberFormat(i18n.language).format(row.priority),
              },
              {
                id: "cap",
                label: t("keys:cap"),
                widthPercent: 14,
                kind: "number",
                cell: (row) => (
                  <>
                    <bdi>{money(row.monthly_cap_usd)}</bdi>
                    {row.cap_unreliable && (
                      <p className={styles.warning}>
                        <WarningMark />
                        {t("keys:unreliableCap")}
                      </p>
                    )}
                  </>
                ),
              },
              {
                id: "status",
                label: t("keys:status"),
                widthPercent: 12,
                cell: (row) => (
                  <div>
                    {row.status === "active" && !row.unreadable && (
                      <span className={styles.success} aria-hidden="true">
                        ✓{" "}
                      </span>
                    )}
                    {(row.unreadable || row.status === "invalid") && (
                      <WarningMark />
                    )}
                    {row.unreadable
                      ? t("keys:unreadable")
                      : row.status === "invalid"
                        ? t("keys:invalid")
                        : t(`common:codes.CredentialStatus.${row.status}`)}
                    {row.unreadable && (
                      <small className={styles.block}>
                        {t("keys:skippedUnreadable")}
                      </small>
                    )}
                    {row.unreadable && row.status === "disabled" && (
                      <small>
                        {t("common:codes.CredentialStatus.disabled")}
                      </small>
                    )}
                  </div>
                ),
              },
              {
                id: "actions",
                label: t("keys:actions"),
                widthPercent: 11,
                kind: "actions",
                cell: (row) => {
                  const repair = row.unreadable || row.status === "invalid";
                  return (
                    <div className={styles.rowActions}>
                      <button
                        className={styles.textButton}
                        type="button"
                        onClick={() => edit(row, repair)}
                        aria-label={
                          repair
                            ? t("keys:replaceNamed", { label: row.label })
                            : t("keys:editNamed", { label: row.label })
                        }
                      >
                        {repair ? t("keys:replace") : t("keys:edit")}
                      </button>
                      <button
                        className={styles.revoke}
                        type="button"
                        aria-label={t("keys:revokeNamed", {
                          label: row.label,
                        })}
                        onClick={() => {
                          setRevokeError(undefined);
                          setRevoking(row);
                        }}
                      >
                        {t("keys:revoke")}
                      </button>
                    </div>
                  );
                },
              },
            ]}
          />
        ))}
      {(page > 1 || (list.data?.length ?? 0) > pageSize) && (
        <Pagination
          page={page}
          onPrevious={
            !list.isPlaceholderData && page > 1
              ? () => turnPage(page - 1)
              : undefined
          }
          onNext={
            !list.isPlaceholderData && (list.data?.length ?? 0) > pageSize
              ? () => turnPage(page + 1)
              : undefined
          }
        />
      )}
      <Dialog
        open={editOpen}
        onOpenChange={(open) => {
          if (!open) closeForm();
        }}
        title={
          adding
            ? t("keys:add")
            : replacing
              ? t("keys:replace")
              : t("keys:edit")
        }
        wide
        busy={busy}
      >
        {editOpen && (
          <CredentialForm
            key={selected?.id ?? "new"}
            credential={selected}
            replace={replacing}
            presets={presets.data ?? []}
            presetsLoading={adding && presets.isPending}
            presetsError={apiMessage(presets.error)}
            retryPresets={() => void presets.refetch()}
            create={async (body) => {
              const { data } = await api.POST("/api/me/credentials", { body });
              return data!;
            }}
            update={async (identifier, body) => {
              const { data } = await api.PATCH(
                "/api/me/credentials/{identifier}",
                {
                  params: { path: { identifier } },
                  body,
                },
              );
              return data!;
            }}
            test={async (credentialId, model) => {
              const { data } = await api.POST("/api/playground/generate", {
                body: {
                  credential_id: credentialId,
                  model,
                  prompt: t("keys:testPrompt"),
                  max_tokens: 12,
                  stream: false,
                },
              });
              if (!data || typeof data === "string")
                throw new ApiError(
                  0,
                  "unexpected",
                  t("errors:writeOutcomeUnknown"),
                );
              return data;
            }}
            onChanged={refresh}
            onBusyChange={setBusy}
            onComplete={(_row, tested) => {
              if (!tested) {
                closeForm();
                notify.saved();
              }
            }}
          />
        )}
      </Dialog>
      <ConfirmDialog
        open={Boolean(revoking)}
        onOpenChange={(open) => {
          if (!open) setRevoking(undefined);
        }}
        title={t("keys:revokeNamed", { label: revoking?.label ?? "" })}
        description={t("keys:revokeHelp")}
        confirmLabel={t("keys:revokeNamed", { label: revoking?.label ?? "" })}
        destructive
        onConfirm={revoke}
      >
        {revokeError && <Notice tone="warning">{revokeError}</Notice>}
      </ConfirmDialog>
    </AccountPage>
  );
}
