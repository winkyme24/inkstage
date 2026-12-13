import * as RadixDialog from "@radix-ui/react-dialog";
import { useRef } from "react";
import type { ReactElement, ReactNode, RefObject } from "react";
import { useTranslation } from "react-i18next";
import styles from "./ScreenPatterns.module.css";

type DialogProps = {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  title: string;
  description?: string;
  trigger?: ReactElement;
  children?: ReactNode;
  actions?: ReactNode;
  wide?: boolean;
  busy?: boolean;
};

export function Dialog({
  open,
  onOpenChange,
  title,
  description,
  trigger,
  children,
  actions,
  wide,
  busy,
  initialFocus,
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
            aria-modal="true"
            aria-busy={busy || undefined}
            onPointerDownOutside={(event) => event.preventDefault()}
            onEscapeKeyDown={(event) => {
              if (busy) event.preventDefault();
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
              if (opener.current?.isConnected) {
                event.preventDefault();
                opener.current.focus();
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
              <RadixDialog.Description>{description}</RadixDialog.Description>
            )}
            {children}
            {actions && <div className={styles.dialogActions}>{actions}</div>}
          </RadixDialog.Content>
        </div>
      </RadixDialog.Portal>
    </RadixDialog.Root>
  );
}

export function ConfirmDialog({
  confirmLabel,
  destructive,
  onConfirm,
  ...dialog
}: Omit<DialogProps, "actions"> & {
  confirmLabel: string;
  destructive?: boolean;
  onConfirm: () => void;
}) {
  const { t } = useTranslation();
  const cancel = useRef<HTMLButtonElement>(null);
  return (
    <Dialog
      {...dialog}
      initialFocus={cancel}
      actions={
        <>
          <button
            type="button"
            ref={cancel}
            disabled={dialog.busy}
            onClick={() => dialog.onOpenChange(false)}
          >
            {t("patterns:cancel")}
          </button>
          <button
            type="button"
            className={destructive ? styles.danger : styles.primary}
            disabled={dialog.busy}
            onClick={onConfirm}
          >
            {confirmLabel}
          </button>
        </>
      }
    />
  );
}
