import { useEffect, useState } from "react";
import { useTranslation } from "react-i18next";
import { QuietAction } from "./Actions";
import { ConfirmDialog } from "./Dialog";
import { Notice } from "./Notice";
import type { Draft } from "./draft-store";

type Recovery<Entry extends Draft> = {
  candidates: readonly Entry[];
  currentTab: string;
  owner: (entry: Entry) => Promise<"open" | "closed" | "unknown">;
  openDraft: (entry: Entry) => void;
  discardSource: (entry: Entry) => Promise<boolean>;
};

export function DraftRecovery<Entry extends Draft>({
  candidates,
  currentTab,
  ...actions
}: Recovery<Entry>) {
  return candidates.map((entry) => (
    <Candidate
      key={entry.version}
      entry={entry}
      own={entry.tabId === currentTab}
      {...actions}
    />
  ));
}

function Candidate<Entry extends Draft>({
  entry,
  own,
  owner,
  openDraft,
  discardSource,
}: Pick<Recovery<Entry>, "owner" | "openDraft" | "discardSource"> & {
  entry: Entry;
  own: boolean;
}) {
  const { t } = useTranslation();
  const [ownership, setOwnership] = useState<"open" | "closed" | "unknown">(
    "unknown",
  );
  const [checking, setChecking] = useState(!own && !!entry.lockedOwner);
  const [confirm, setConfirm] = useState(false);
  const [failed, setFailed] = useState(false);
  useEffect(() => {
    let active = true;
    let running = false;
    let timer: number | undefined;
    async function refresh() {
      if (running) return;
      window.clearTimeout(timer);
      running = true;
      const result = await owner(entry).catch(() => "unknown" as const);
      running = false;
      if (!active) return;
      setOwnership(result);
      setChecking(false);
      if (!own && result === "open" && !document.hidden)
        timer = window.setTimeout(() => void refresh(), 1000);
    }
    void refresh();
    window.addEventListener("focus", refresh);
    document.addEventListener("visibilitychange", refresh);
    return () => {
      active = false;
      window.clearTimeout(timer);
      window.removeEventListener("focus", refresh);
      document.removeEventListener("visibilitychange", refresh);
    };
  }, [entry, own, owner]);

  if (checking) return null;

  return (
    <>
      <Notice
        action={
          <>
            <QuietAction onClick={() => openDraft(entry)}>
              {t("drafts:openDraft")}
            </QuietAction>
            {!own && ownership === "closed" && (
              <QuietAction
                onClick={() => {
                  setFailed(false);
                  setConfirm(true);
                }}
              >
                {t("drafts:discardDraft")}
              </QuietAction>
            )}
          </>
        }
      >
        {ownership === "closed"
          ? t("drafts:closedDraft")
          : ownership === "open" && !own
            ? t("drafts:openWindowDraft")
            : t("drafts:earlierDraft")}
      </Notice>
      <ConfirmDraftDiscard
        open={confirm}
        onOpenChange={setConfirm}
        failed={failed}
        onDiscard={async () => {
          if (!(await discardSource(entry))) {
            setFailed(true);
            return false;
          }
          setConfirm(false);
        }}
      />
    </>
  );
}

export function ConfirmDraftDiscard({
  open,
  onOpenChange,
  failed,
  onDiscard,
}: {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  failed?: boolean;
  onDiscard: () => void | false | Promise<void | false>;
}) {
  const { t } = useTranslation();
  return (
    <ConfirmDialog
      open={open}
      onOpenChange={onOpenChange}
      title={t("drafts:discardQuestion")}
      confirmLabel={t("drafts:discardDraft")}
      destructive
      onConfirm={onDiscard}
    >
      {failed && <Notice tone="warning">{t("drafts:actionFailed")}</Notice>}
    </ConfirmDialog>
  );
}
