import { useEffect, useId, useLayoutEffect, useRef, useState } from "react";
import { matchPath, NavLink, useLocation } from "react-router";
import { useTranslation } from "react-i18next";
import styles from "./AppFrame.module.css";

interface ProjectLink {
  id: string;
  to: string;
  end: boolean;
  label: string;
}

interface Layout {
  compact: boolean;
  hidden: readonly string[];
}

const full: Layout = { compact: false, hidden: [] };
const compact: Layout = { compact: true, hidden: [] };

function fitLinks(
  entries: readonly { id: string; width: number }[],
  available: number,
  regularGap: number,
  compactGap: number,
  moreWidth: number,
): Layout {
  const total = entries.reduce((sum, entry) => sum + entry.width, 0);
  const gaps = entries.length - 1;
  if (total + regularGap * gaps <= available) return full;
  if (total + compactGap * gaps <= available) return compact;

  const removable = entries
    .filter(({ id }) => id !== "outline" && id !== "scenes")
    .reverse();
  const priority = [
    ...removable.filter(({ id }) => id === "transfer"),
    ...removable.filter(({ id }) => id === "settings"),
    ...removable.filter(({ id }) => id !== "transfer" && id !== "settings"),
  ];
  const hidden: string[] = [];
  let needed = total + compactGap * entries.length + moreWidth;
  for (const { id, width } of priority) {
    hidden.push(id);
    needed -= width + compactGap;
    if (needed <= available) break;
  }
  return { compact: true, hidden };
}

export function ProjectNavigation({
  links,
}: {
  links: readonly ProjectLink[];
}) {
  const { t } = useTranslation();
  const { pathname } = useLocation();
  const menuId = useId();
  const nav = useRef<HTMLElement>(null);
  const measurements = useRef<HTMLDivElement>(null);
  const narrowGap = useRef<HTMLSpanElement>(null);
  const disclosure = useRef<HTMLDivElement>(null);
  const trigger = useRef<HTMLButtonElement>(null);
  const popup = useRef<HTMLDivElement>(null);
  const focusLast = useRef(false);
  const measured = useRef(full);
  const restoreFocus = useRef<string | undefined>(undefined);
  const [layout, setLayout] = useState(full);
  const [isOpen, setOpen] = useState(false);
  const overflow = links.filter(({ id }) => layout.hidden.includes(id));
  const open = isOpen && overflow.length > 0;
  const moreLabel = t("shell:moreProjectPages");

  function isCurrent({ to, end }: ProjectLink) {
    return Boolean(matchPath({ path: to, end }, pathname));
  }

  useLayoutEffect(() => {
    const rail = measurements.current;
    const container = nav.current;
    const gap = narrowGap.current;
    if (!rail || !container || !gap) return;

    function measure() {
      if (!rail || !container || !gap) return;
      const widths = Array.from(
        rail.children,
        (item) => item.getBoundingClientRect().width,
      );
      const next = rail.getClientRects().length
        ? fitLinks(
            links.map(({ id }, index) => ({ id, width: widths[index] ?? 0 })),
            container.getBoundingClientRect().width,
            Number.parseFloat(getComputedStyle(rail).columnGap),
            gap.getBoundingClientRect().width,
            widths[links.length] ?? 0,
          )
        : full;
      const previous = measured.current;
      if (
        previous.compact === next.compact &&
        previous.hidden.length === next.hidden.length &&
        previous.hidden.every((id, index) => id === next.hidden[index])
      )
        return;

      const active = document.activeElement;
      if (active instanceof HTMLElement && container.contains(active)) {
        restoreFocus.current =
          active.dataset.projectLink ??
          links.find(({ id }) => previous.hidden.includes(id))?.id;
      }
      measured.current = next;
      if (next.hidden.length === 0) setOpen(false);
      setLayout(next);
    }

    measure();
    if (typeof ResizeObserver === "undefined") return;
    const observer = new ResizeObserver(measure);
    observer.observe(container);
    observer.observe(rail);
    return () => observer.disconnect();
  }, [links, pathname, moreLabel]);

  useLayoutEffect(() => {
    const id = restoreFocus.current;
    restoreFocus.current = undefined;
    if (id && !nav.current?.contains(document.activeElement)) {
      const anchor = Array.from(nav.current?.querySelectorAll("a") ?? []).find(
        (item) => item.dataset.projectLink === id,
      );
      (anchor ?? trigger.current)?.focus();
      return;
    }
    if (open && !popup.current?.contains(document.activeElement)) {
      const items = popup.current?.querySelectorAll("a");
      if (items) items[focusLast.current ? items.length - 1 : 0]?.focus();
    }
  }, [open, layout]);

  useEffect(() => {
    if (!open) return;
    function outside(event: PointerEvent) {
      if (
        event.target instanceof Node &&
        !disclosure.current?.contains(event.target)
      )
        setOpen(false);
    }
    document.addEventListener("pointerdown", outside);
    return () => document.removeEventListener("pointerdown", outside);
  }, [open]);

  function close() {
    trigger.current?.focus();
    setOpen(false);
  }

  function link({ id, label, to, end }: ProjectLink, inPopup = false) {
    return (
      <NavLink
        key={id}
        data-project-link={id}
        to={to}
        end={end}
        onClick={
          inPopup
            ? (event) => {
                if (
                  !event.metaKey &&
                  !event.ctrlKey &&
                  !event.altKey &&
                  !event.shiftKey
                )
                  close();
              }
            : undefined
        }
      >
        {label}
      </NavLink>
    );
  }

  return (
    <nav
      ref={nav}
      aria-label={t("shell:projectNav")}
      className={styles.nav + " " + styles.projectNav}
      data-compact={layout.compact || undefined}
    >
      {links
        .filter(({ id }) => !layout.hidden.includes(id))
        .map((entry) => link(entry))}
      {overflow.length > 0 && (
        <div
          className={styles.navDisclosure}
          ref={disclosure}
          onBlur={(event) => {
            if (!event.currentTarget.contains(event.relatedTarget))
              setOpen(false);
          }}
          onKeyDown={(event) => {
            if (event.key === "Escape" && open) {
              event.preventDefault();
              event.stopPropagation();
              close();
            }
          }}
        >
          <button
            type="button"
            className={styles.navMore}
            ref={trigger}
            data-current={overflow.some(isCurrent) || undefined}
            aria-expanded={open}
            aria-controls={open ? menuId : undefined}
            aria-label={
              overflow.some(isCurrent)
                ? t("shell:moreProjectPagesCurrent")
                : undefined
            }
            onClick={() => {
              focusLast.current = false;
              if (open) close();
              else setOpen(true);
            }}
            onKeyDown={(event) => {
              if (event.key !== "ArrowDown" && event.key !== "ArrowUp") return;
              event.preventDefault();
              focusLast.current = event.key === "ArrowUp";
              if (open) {
                const items = popup.current?.querySelectorAll("a");
                if (items)
                  items[focusLast.current ? items.length - 1 : 0]?.focus();
              } else setOpen(true);
            }}
          >
            {moreLabel}
          </button>
          {open && (
            <div
              ref={popup}
              id={menuId}
              className={styles.navPopup}
              onKeyDown={(event) => {
                const items = Array.from(
                  event.currentTarget.querySelectorAll("a"),
                );
                const index = items.findIndex((item) => item === event.target);
                switch (event.key) {
                  case "ArrowDown":
                    items[(index + 1) % items.length]?.focus();
                    break;
                  case "ArrowUp":
                    items[(index - 1 + items.length) % items.length]?.focus();
                    break;
                  case "Home":
                    items[0]?.focus();
                    break;
                  case "End":
                    items.at(-1)?.focus();
                    break;
                  default:
                    return;
                }
                event.preventDefault();
              }}
            >
              {overflow.map((entry) => link(entry, true))}
            </div>
          )}
        </div>
      )}
      <div className={styles.navMeasure} aria-hidden="true">
        <span ref={narrowGap} className={styles.narrowGap} />
        <div ref={measurements} className={styles.navMeasureRail}>
          {links.map((entry) => (
            <span key={entry.id} data-current={isCurrent(entry) || undefined}>
              {entry.label}
            </span>
          ))}
          <span className={styles.navMore}>{moreLabel}</span>
        </div>
      </div>
    </nav>
  );
}
