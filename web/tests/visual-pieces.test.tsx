// @vitest-environment jsdom
import "@testing-library/jest-dom/vitest";
import { cleanup, render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { I18nextProvider } from "react-i18next";
import { afterEach, expect, it, vi } from "vitest";
import type { ReactNode } from "react";
import { initializeI18n } from "../src/locales/i18n";
import {
  ConflictNotice,
  FoldingDetails,
  OptionCard,
  PinMark,
  StateMark,
} from "../src/shared/VisualPieces";
import { ErrorState } from "../src/shared/RegionStates";

afterEach(cleanup);

async function show(children: ReactNode, locale = "en") {
  const language = await initializeI18n(locale);
  render(<I18nextProvider i18n={language}>{children}</I18nextProvider>);
}

it("pairs each of the three distinct state shapes with a visible Chinese label", async () => {
  await show(
    <>
      <StateMark state="fixed" />
      <StateMark state="rough" />
      <StateMark state="open" />
    </>,
    "zh-CN",
  );
  for (const [label, state] of [
    ["已定", "fixed"],
    ["草拟", "rough"],
    ["空缺", "open"],
  ] as const) {
    const mark = screen.getByText(label);
    expect(mark).toHaveAttribute("data-state", state);
    expect(mark.firstElementChild).toHaveAttribute("aria-hidden", "true");
  }
});

it("uses the shared English state labels", async () => {
  await show(
    <>
      <StateMark state="fixed" />
      <StateMark state="rough" />
      <StateMark state="open" />
    </>,
  );
  expect(screen.getByText("Fixed")).toBeVisible();
  expect(screen.getByText("Rough")).toBeVisible();
  expect(screen.getByText("Open")).toBeVisible();
});

it("shows a decorative warning in a region error", async () => {
  await show(<ErrorState message="Could not load the page." />);
  const alert = screen.getByRole("alert");
  expect(alert).toHaveTextContent("Could not load the page.");
  expect(alert.querySelector("[aria-hidden=true]")).toHaveTextContent("⚠");
});

it("names the star independently of any node state", async () => {
  await show(<PinMark />);
  expect(screen.getByRole("img", { name: "Pinned" })).toHaveTextContent("★");
});

it("exposes selection, the full summary and metadata, and activates by keyboard", async () => {
  const select = vi.fn();
  await show(
    <OptionCard
      title="A new route"
      summary="It keeps the existing sequence intact."
      count={3}
      surprising
      selected
      onSelect={select}
    />,
  );
  const card = screen.getByRole("button", {
    name: "A new route",
    pressed: true,
  });
  expect(card).toHaveAccessibleDescription(
    "Unexpected 3 nodes It keeps the existing sequence intact.",
  );
  expect(card).toHaveTextContent("·");
  await userEvent.tab();
  expect(card).toHaveFocus();
  await userEvent.keyboard("{Enter}");
  expect(select).toHaveBeenCalledOnce();
});

it("displays the conflict label and full explanation without interaction", async () => {
  await show(
    <ConflictNotice>The date clashes with the calendar entry.</ConflictNotice>,
  );
  expect(screen.getByText("Conflict")).toBeVisible();
  expect(
    screen.getByText("The date clashes with the calendar entry."),
  ).toBeVisible();
});

it("keeps focus on the folding control and updates its label and relationship", async () => {
  await show(
    <FoldingDetails details={<a href="#places">Places</a>}>
      Reading area
    </FoldingDetails>,
  );
  const toggle = screen.getByRole("button", {
    name: "Show related cards",
    expanded: false,
  });
  const details = screen.getByRole("complementary", { name: "Related cards" });
  expect(toggle).toHaveAttribute("aria-controls", details.id);
  expect(details).toHaveAttribute("data-expanded", "false");
  const scroll = vi.spyOn(window, "scrollBy").mockImplementation(() => {});
  vi.spyOn(toggle, "getBoundingClientRect").mockReturnValue(
    new DOMRect(0, 30, 120, 40),
  );
  vi.spyOn(details, "getBoundingClientRect").mockReturnValue(
    new DOMRect(0, 70, 120, window.innerHeight),
  );
  await userEvent.tab();
  await userEvent.keyboard(" ");
  expect(
    screen.getByRole("button", { name: "Hide related cards", expanded: true }),
  ).toHaveFocus();
  expect(details).toHaveAttribute("data-expanded", "true");
  expect(scroll).toHaveBeenCalledWith({ top: 30, behavior: "instant" });
  scroll.mockRestore();
  await userEvent.keyboard("{Enter}");
  expect(
    screen.getByRole("button", { name: "Show related cards", expanded: false }),
  ).toHaveFocus();
});
