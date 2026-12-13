import { useEffect, useId, useLayoutEffect, useRef, useState } from "react";
import styles from "./ScreenPatterns.module.css";

type Action = {
  id: string;
  label: string;
  current?: boolean;
  destructive?: boolean;
  group?: string;
} & (
  | { onSelect: () => void; disabledReason?: never }
  | { onSelect?: never; disabledReason: string }
);

export function ActionMenu({
  label,
  actions,
  align = "start",
}: {
  label: string;
  actions: readonly Action[];
  align?: "start" | "end";
}) {
  const id = useId();
  const wrapper = useRef<HTMLDivElement>(null);
  const trigger = useRef<HTMLButtonElement>(null);
  const menu = useRef<HTMLDivElement>(null);
  const initial = useRef(0);
  const [open, setOpen] = useState(false);

  function show(fromEnd = false) {
    initial.current = fromEnd ? actions.length - 1 : 0;
    setOpen(true);
  }

  function close(returnFocus: boolean) {
    if (returnFocus) trigger.current?.focus();
    setOpen(false);
  }

  useLayoutEffect(() => {
    if (open) {
      const popup = menu.current;
      if (popup && typeof popup.showPopover === "function") {
        popup.showPopover();
      }
      popup
        ?.querySelectorAll<HTMLButtonElement>("[role=menuitem]")
        [initial.current]?.focus();
    }
  }, [open]);

  useEffect(() => {
    if (!open) return;
    function onOutsidePointer(event: PointerEvent) {
      if (
        event.target instanceof Node &&
        !wrapper.current?.contains(event.target)
      )
        setOpen(false);
    }
    document.addEventListener("pointerdown", onOutsidePointer);
    return () => document.removeEventListener("pointerdown", onOutsidePointer);
  }, [open]);

  return (
    <div
      ref={wrapper}
      className={styles.menuWrapper}
      data-align={align}
      data-open={open || undefined}
      onBlur={(event) => {
        if (!event.currentTarget.contains(event.relatedTarget)) setOpen(false);
      }}
    >
      <button
        type="button"
        id={id + "-trigger"}
        ref={trigger}
        aria-haspopup="menu"
        aria-expanded={open}
        aria-controls={open ? id : undefined}
        disabled={actions.length === 0}
        onClick={() => {
          if (open) close(true);
          else show();
        }}
        onKeyDown={(event) => {
          if (event.key !== "ArrowDown" && event.key !== "ArrowUp") return;
          event.preventDefault();
          show(event.key === "ArrowUp");
        }}
      >
        {label}
      </button>
      {open && (
        <div
          id={id}
          role="menu"
          popover={
            typeof HTMLElement !== "undefined" &&
            typeof HTMLElement.prototype.showPopover === "function"
              ? "manual"
              : undefined
          }
          aria-labelledby={id + "-trigger"}
          ref={menu}
          className={styles.menu}
          onKeyDown={(event) => {
            const items = Array.from(
              event.currentTarget.querySelectorAll<HTMLButtonElement>(
                "[role=menuitem]",
              ),
            );
            const current = items.findIndex(
              (item) => item === document.activeElement,
            );
            if (event.key === "Escape") {
              event.preventDefault();
              event.stopPropagation();
              close(true);
            } else if (event.key === "Tab") {
              close(true);
            } else if (
              ["ArrowDown", "ArrowUp", "Home", "End"].includes(event.key)
            ) {
              event.preventDefault();
              const index =
                event.key === "Home"
                  ? 0
                  : event.key === "End"
                    ? items.length - 1
                    : (current +
                        (event.key === "ArrowDown" ? 1 : -1) +
                        items.length) %
                      items.length;
              items[index]?.focus();
            }
          }}
        >
          {actions.map((action, index) => {
            const reason = id + "-" + action.id;
            return (
              <button
                key={action.id}
                type="button"
                role="menuitem"
                tabIndex={-1}
                data-danger={action.destructive || undefined}
                data-new-group={
                  (index > 0 && action.group !== actions[index - 1]?.group) ||
                  undefined
                }
                aria-current={action.current || undefined}
                aria-disabled={!action.onSelect || undefined}
                aria-describedby={action.disabledReason ? reason : undefined}
                aria-labelledby={reason + "-label"}
                onClick={() => {
                  if (!action.onSelect) return;
                  close(true);
                  action.onSelect();
                }}
              >
                <span id={reason + "-label"}>{action.label}</span>
                {action.disabledReason && (
                  <span id={reason} className={styles.menuReason}>
                    {action.disabledReason}
                  </span>
                )}
              </button>
            );
          })}
        </div>
      )}
    </div>
  );
}
