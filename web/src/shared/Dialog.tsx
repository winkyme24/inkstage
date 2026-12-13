import * as RadixDialog from "@radix-ui/react-dialog";
import { useLayoutEffect, useRef, useState } from "react";
import type { ReactElement, ReactNode, RefObject } from "react";
import { useTranslation } from "react-i18next";
import { PrimaryAction, QuietAction } from "./Actions";
import { Notice } from "./Notice";
import styles from "./ScreenPatterns.module.css";

type DialogProps = {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  title: string;
  description?: string;
  descriptionClassName?: string;
  trigger?: ReactElement;
  children?: ReactNode;
  actions?: ReactNode;
  wide?: boolean;
  scrollBody?: boolean;
  busy?: boolean;
  restoreFocus?: () => HTMLElement | null | undefined;
};

export function Dialog({
  open,
  onOpenChange,
  title,
  description,
  descriptionClassName,
  trigger,
  children,
  actions,
  wide,
  scrollBody,
  busy,
  initialFocus,
  restoreFocus,
}: DialogProps & { initialFocus?: RefObject<HTMLElement | null> }) {
  const { t } = useTranslation();
  const opener = useRef<HTMLElement | null>(null);
  return (
    <RadixDialog.Root
      open={open}
      onOpenChange={(next) => {
        if (next || !busy) onOpenChange(next);
      }}
    >
      {trigger && <RadixDialog.Trigger asChild>{trigger}</RadixDialog.Trigger>}
      <RadixDialog.Portal>
        {/* Radix Overlay's scroll lock injects a style element. The fixed
            viewport and document scroll lock are supplied by our stylesheet. */}
        <div className={styles.dialogViewport}>
          <RadixDialog.Content
            {...(description ? {} : { "aria-describedby": undefined })}
            className={styles.dialog}
            data-wide={wide || undefined}
            data-scroll-body={scrollBody || undefined}
            aria-modal="true"
            aria-busy={busy || undefined}
            onPointerDownOutside={(event) => event.preventDefault()}
            onEscapeKeyDown={(event) => {
              if (
                busy ||
                (event.target instanceof Element &&
                  event.target.closest("[role=menu]"))
              )
                event.preventDefault();
            }}
            onOpenAutoFocus={(event) => {
              opener.current =
                document.activeElement instanceof HTMLElement &&
                document.activeElement !== document.body
                  ? document.activeElement
                  : null;
              if (initialFocus?.current) {
                event.preventDefault();
                initialFocus.current.focus();
              }
            }}
            onCloseAutoFocus={(event) => {
              const destination = restoreFocus?.() ?? opener.current;
              if (destination?.isConnected) {
                event.preventDefault();
                destination.focus();
              }
              opener.current = null;
            }}
          >
            <div className={styles.dialogHeading}>
              <RadixDialog.Title>{title}</RadixDialog.Title>
              <RadixDialog.Close
                type="button"
                className={styles.dialogClose}
                disabled={busy}
                aria-label={t("patterns:close")}
              >
                <span aria-hidden="true">×</span>
              </RadixDialog.Close>
            </div>
            {description && (
              <RadixDialog.Description className={descriptionClassName}>
                {description}
              </RadixDialog.Description>
            )}
            {scrollBody ? (
              <div className={styles.dialogBody}>{children}</div>
            ) : (
              children
            )}
            {actions && <div className={styles.dialogActions}>{actions}</div>}
          </RadixDialog.Content>
        </div>
      </RadixDialog.Portal>
    </RadixDialog.Root>
  );
}

export function ConfirmDialog({
  confirmLabel,
  cancelLabel,
  destructive,
  beforeConfirm,
  initialFocus,
  focusConfirm,
  confirmDisabled,
  onConfirm,
  ...dialog
}: Omit<DialogProps, "actions"> & {
  confirmLabel: string;
  cancelLabel?: string;
  destructive?: boolean;
  beforeConfirm?: ReactNode;
  initialFocus?: RefObject<HTMLElement | null>;
  focusConfirm?: boolean;
  confirmDisabled?: boolean;
  onConfirm: () => void | false | Promise<void | false>;
}) {
  const { t } = useTranslation();
  const cancel = useRef<HTMLButtonElement>(null);
  const primary = useRef<HTMLButtonElement>(null);
  const locked = useRef<symbol | undefined>(undefined);
  const wasBusy = useRef(dialog.busy);
  const [confirming, setConfirming] = useState(false);
  const busy = dialog.busy || confirming;

  function unlock() {
    locked.current = undefined;
    setConfirming(false);
  }

  useLayoutEffect(() => {
    if (!dialog.open || (wasBusy.current && !dialog.busy)) unlock();
    wasBusy.current = dialog.busy;
  }, [dialog.open, dialog.busy]);

  async function confirm() {
    if (locked.current || dialog.busy || confirmDisabled) return;
    const attempt = Symbol();
    locked.current = attempt;
    setConfirming(true);
    try {
      if ((await onConfirm()) === false && locked.current === attempt) unlock();
    } catch (error) {
      if (locked.current === attempt) unlock();
      throw error;
    }
  }
  return (
    <Dialog
      {...dialog}
      busy={busy}
      initialFocus={
        initialFocus ?? (focusConfirm && !confirmDisabled ? primary : cancel)
      }
      actions={
        <>
          <QuietAction
            ref={cancel}
            disabled={busy}
            onClick={() => dialog.onOpenChange(false)}
          >
            {cancelLabel ?? t("patterns:cancel")}
          </QuietAction>
          {beforeConfirm}
          <PrimaryAction
            ref={primary}
            destructive={destructive}
            aria-disabled={busy || undefined}
            disabled={confirmDisabled}
            onClick={(event) => {
              if (event.detail <= 1) void confirm();
            }}
          >
            {confirmLabel}
          </PrimaryAction>
        </>
      }
    />
  );
}

export function DraftDialog({
  dirty,
  discard,
  cancelLabel,
  actions,
  onOpenChange,
  ...dialog
}: DialogProps & {
  initialFocus?: RefObject<HTMLElement | null>;
  dirty: boolean;
  discard: () => boolean;
  cancelLabel?: string;
}) {
  const { t } = useTranslation();
  const [confirming, setConfirming] = useState(false);
  const [failed, setFailed] = useState(false);

  function requestClose() {
    if (dialog.busy) return;
    if (dirty) {
      setFailed(false);
      setConfirming(true);
    } else {
      onOpenChange(false);
    }
  }

  return (
    <>
      <Dialog
        {...dialog}
        onOpenChange={(open) => {
          if (open) onOpenChange(true);
          else requestClose();
        }}
        actions={
          <>
            <QuietAction disabled={dialog.busy} onClick={requestClose}>
              {cancelLabel ?? t("patterns:cancel")}
            </QuietAction>
            {actions}
          </>
        }
      />
      <ConfirmDialog
        open={dialog.open && confirming}
        onOpenChange={setConfirming}
        title={t("drafts:discardChangesTitle")}
        cancelLabel={t("drafts:continueEditing")}
        confirmLabel={t("drafts:discardChanges")}
        destructive
        onConfirm={() => {
          if (!discard()) {
            setFailed(true);
            return false;
          }
          setConfirming(false);
          onOpenChange(false);
        }}
      >
        {failed && <Notice tone="warning">{t("drafts:actionFailed")}</Notice>}
      </ConfirmDialog>
    </>
  );
}
