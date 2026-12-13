import {
  keepPreviousData,
  useQuery,
  useQueryClient,
} from "@tanstack/react-query";
import { useEffect, useRef, useState } from "react";
import {
  useLocation,
  useNavigate,
  useParams,
  useSearchParams,
} from "react-router";
import { useTranslation } from "react-i18next";
import { useApi } from "../../shell/api-context";
import { registerNavigation } from "../../shell/navigation";
import { useNotify } from "../../shell/notifications";
import { registerShellRoute } from "../../shell/routes";
import { useSignedInUser } from "../../shell/user-context";
import { AccountPage } from "../../shared/ScreenLayout";
import { DataTable, Pagination } from "../../shared/Collection";
import { ConfirmDialog, Dialog } from "../../shared/Dialog";
import { Notice } from "../../shared/Notice";
import { PricingBasis } from "../../shared/PricingBasis";
import { EmptyState, ErrorState } from "../../shared/RegionStates";
import { WarningMark } from "../../shared/WarningMark";
import { UnsettledCalls } from "../../shared/UnsettledCalls";
import { CredentialForm } from "./CredentialForm";
import { credentialKeys } from "./keys";
import { apiMessage } from "./model";
import type { Credential } from "./model";
import { TierName } from "./Results";
import { useCredentialActions } from "./useCredentialActions";
import { useDiscardGuard } from "./useDiscardGuard";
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
  const adding = !credential && params.get("action") === "add";
  const [busy, setBusy] = useState(false);
  const [revoking, setRevoking] = useState<Credential>();
  const [revokeError, setRevokeError] = useState<string>();
  const [revoked, setRevoked] = useState(false);
  const addButton = useRef<HTMLButtonElement>(null);
  const actions = useCredentialActions(adding);
  const { allowClose, allowBack, setDirty } = useDiscardGuard(
    location.key,
    t("keys:discard"),
    busy,
  );
  const rows = list.data?.slice(0, pageSize) ?? [];
  const selected = rows.find((row) => row.id === credential);
  const [remembered, setRemembered] = useState<Credential>();
  const [replacement, setReplacement] = useState<string>();
  const editor =
    selected ?? (remembered?.id === credential ? remembered : undefined);
  const editorId = adding ? "new" : credential;
  const replacing =
    params.get("action") === "replace" ||
    (replacement === editorId && editorId !== undefined);
  const editOpen = adding || editor !== undefined;
  const disappeared =
    !!editor && !selected && list.isSuccess && !list.isPlaceholderData;

  useEffect(() => {
    if (selected) setRemembered(selected);
  }, [selected]);

  useEffect(() => {
    if (!editorId) {
      setDirty(false);
      setReplacement(undefined);
      setRemembered(undefined);
    }
  }, [editorId, setDirty]);

  function refresh() {
    void queryClient.invalidateQueries({
      queryKey: credentialKeys.scope(userId),
    });
  }

  function closeForm() {
    setDirty(false);
    if (location.state?.keysEditor === true) {
      allowBack();
      void navigate(-1);
      return;
    }
    const search = new URLSearchParams(params);
    search.delete("action");
    void navigate(
      { pathname: route, search: search.toString() },
      { replace: true },
    );
  }

  function requestClose() {
    if (allowClose()) closeForm();
  }

  function add() {
    const search = new URLSearchParams(location.search);
    search.set("action", "add");
    void navigate(
      { pathname: route, search: search.toString() },
      { state: { keysEditor: true } },
    );
  }

  function edit(row: Credential, replace: boolean) {
    const search = new URLSearchParams(location.search);
    if (replace) search.set("action", "replace");
    else search.delete("action");
    void navigate(
      { pathname: route + "/" + row.id, search: search.toString() },
      { state: { keysEditor: true } },
    );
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
          onClick={add}
        >
          {t("keys:add")}
        </button>
      }
    >
      <Notice tone="info">{t("keys:storage")}</Notice>
      <PricingBasis />
      {revoked && <Notice tone="success">{t("keys:revoked")}</Notice>}
      {list.error && (
        <ErrorState
          heading="h2"
          message={apiMessage(list.error) ?? t("errors:unexpected")}
          retry={() => void list.refetch()}
        />
      )}
      {credential && !editor && list.isSuccess && !list.isPlaceholderData && (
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
            verticalAlign="middle"
            caption={t("keys:title")}
            rows={rows}
            rowId={(row) => row.id}
            rowHeaderWeight="normal"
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
                widthPercent: i18n.language.startsWith("zh") ? 32 : 27,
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
                widthPercent: i18n.language.startsWith("zh") ? 15.5 : 21,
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
                widthPercent: i18n.language.startsWith("zh") ? 6 : 8,
                kind: "number",
                cell: (row) =>
                  new Intl.NumberFormat(i18n.language).format(row.priority),
              },
              {
                id: "cap",
                label: t("keys:cap"),
                widthPercent: i18n.language.startsWith("zh") ? 15.5 : 14,
                kind: "number",
                cell: (row) => (
                  <>
                    <bdi>{money(row.monthly_cap_usd)}</bdi>
                    {row.monthly_cap_usd !== null && (
                      <ul className={styles.modelList}>
                        {(["text.fast", "text.strong"] as const).map((tier) => (
                          <li className={styles.priceNote} key={tier}>
                            <TierName tier={tier} /> ·{" "}
                            {!row.tier_models?.[tier]
                              ? t("keys:noModel")
                              : row.priced[tier]
                                ? t("keys:priced")
                                : t("keys:unpriced")}
                          </li>
                        ))}
                      </ul>
                    )}
                  </>
                ),
              },
              {
                id: "status",
                label: t("keys:status"),
                widthPercent: i18n.language.startsWith("zh") ? 23 : 19,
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
                    {!row.unreadable && row.status === "invalid" && (
                      <small className={styles.block}>
                        {t("keys:providerRejected")}
                      </small>
                    )}
                    {row.cap_unreliable && (
                      <small className={styles.warning}>
                        <WarningMark />
                        {t("keys:unreliableCap")}
                      </small>
                    )}
                    {row.unsettled_calls > 0 && (
                      <small className={styles.block}>
                        <UnsettledCalls count={row.unsettled_calls} />
                      </small>
                    )}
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
                widthPercent: i18n.language.startsWith("zh") ? 8 : 11,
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
      {rows.length > 0 && (
        <div className={styles.notes}>
          <p>{t("keys:unpricedCap")}</p>
          <p>{t("keys:capInFlight")}</p>
          <p>{t("keys:capSettledCosts")}</p>
        </div>
      )}
      <Dialog
        open={editOpen}
        onOpenChange={(open) => {
          if (!open) requestClose();
        }}
        title={
          replacing
            ? t("keys:replace")
            : adding
              ? t("keys:add")
              : t("keys:edit")
        }
        wide
        busy={busy}
      >
        {editOpen && (
          <CredentialForm
            key={editorId}
            credential={editor}
            replace={replacing}
            {...actions}
            missing={disappeared}
            onClose={requestClose}
            onDirtyChange={setDirty}
            onReplace={() => setReplacement(editorId)}
            onBusyChange={setBusy}
            onComplete={(row, tested, passed) => {
              actions.onComplete(row, tested, passed);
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
