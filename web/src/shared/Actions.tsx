import type { ComponentProps } from "react";
import { Link } from "react-router";
import styles from "./ScreenPatterns.module.css";

export function QuietAction({
  destructive,
  className,
  ...props
}: ComponentProps<"button"> & { destructive?: boolean }) {
  return (
    <button
      type="button"
      {...props}
      className={[styles.quietAction, className].filter(Boolean).join(" ")}
      data-destructive={destructive || undefined}
    />
  );
}

export function QuietLink({
  destructive,
  className,
  ...props
}: ComponentProps<typeof Link> & { destructive?: boolean }) {
  return (
    <Link
      {...props}
      className={[styles.quietAction, className].filter(Boolean).join(" ")}
      data-destructive={destructive || undefined}
    />
  );
}

export function PrimaryAction({
  destructive,
  className,
  ...props
}: ComponentProps<"button"> & { destructive?: boolean }) {
  return (
    <button
      type="button"
      {...props}
      className={[
        styles.primaryAction,
        destructive ? styles.danger : styles.primary,
        className,
      ]
        .filter(Boolean)
        .join(" ")}
    />
  );
}

export function PrimaryLink({
  className,
  ...props
}: ComponentProps<typeof Link>) {
  return (
    <Link
      {...props}
      className={[styles.primaryAction, styles.primary, className]
        .filter(Boolean)
        .join(" ")}
    />
  );
}
