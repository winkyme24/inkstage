// @vitest-environment jsdom
import "@testing-library/jest-dom/vitest";
import {
  cleanup,
  fireEvent,
  render,
  screen,
  within,
} from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { useState } from "react";
import type { ReactNode } from "react";
import { I18nextProvider } from "react-i18next";
import { afterEach, expect, it, vi } from "vitest";
import { axe } from "vitest-axe";
import { initializeI18n } from "../src/locales/i18n";
import {
  CardPicker,
  type CardPickerCard,
  type CardPickerSelection,
} from "../src/shared/CardPicker";

afterEach(cleanup);

async function show(locale: "en" | "zh-CN", content: ReactNode) {
  const i18n = await initializeI18n(locale);
  return render(
    <I18nextProvider i18n={i18n}>
      <main lang={locale}>{content}</main>
    </I18nextProvider>,
  );
}

const oldCards: CardPickerCard[] = Array.from({ length: 28 }, (_, index) => ({
  id: "old-" + index,
  name: "Existing " + index,
  kind: "lore",
}));
const longName =
  "沿着山城旧站一路延伸直到雨水汇入河道之前的那段非常长的街道名称";
const station: CardPickerCard = {
  id: "station",
  name: longName,
  kind: "place",
};
const item: CardPickerCard = { id: "ticket", name: "旧车票", kind: "item" };
const missing: CardPickerSelection = {
  id: "missing",
  name: "旧地图",
  missing: true,
};

it(
  "uses the outline node cap and preserves order when removing a missing card",
  { timeout: 20_000 },
  async () => {
    let value: readonly CardPickerSelection[] = [];
    function OutlineNodeCards() {
      const [selected, setSelected] = useState<CardPickerSelection[]>([
        ...oldCards,
        missing,
      ]);
      value = selected;
      return (
        <CardPicker
          label="节点卡片"
          query=""
          onQueryChange={() => {}}
          results={[item, station]}
          selected={selected}
          onSelectionChange={setSelected}
          maxSelections={30}
        />
      );
    }
    await show("zh-CN", <OutlineNodeCards />);
    const search = screen.getByRole("searchbox", { name: "搜索卡片" });
    search.focus();
    fireEvent.keyDown(search, { key: "ArrowDown" });
    const place = within(screen.getByRole("list", { name: "地点" }));
    expect(place.getByRole("button", { name: longName })).toHaveFocus();
    fireEvent.click(place.getByRole("button", { name: longName }));
    expect(place.getByRole("button", { name: longName })).toHaveAttribute(
      "aria-pressed",
      "true",
    );
    expect(value.map(({ id }) => id)).toEqual([
      ...oldCards.map(({ id }) => id),
      "missing",
      "station",
    ]);
    fireEvent.keyDown(place.getByRole("button", { name: longName }), {
      key: "End",
    });
    const ticket = screen.getByRole("button", { name: "旧车票" });
    expect(ticket).toHaveFocus();
    expect(ticket).toHaveAttribute("aria-disabled", "true");
    expect(ticket).toHaveAccessibleDescription(
      "移除一张已选卡片后可继续添加。",
    );
    fireEvent.click(ticket);
    expect(value).toHaveLength(30);
    const chosen = within(screen.getByRole("list", { name: "已选卡片" }));
    expect(chosen.getByText("引用缺失")).toBeVisible();
    const remove = chosen.getByRole("button", { name: "移除 旧地图" });
    remove.focus();
    fireEvent.click(remove);
    expect(
      chosen.getByRole("button", { name: "移除 " + longName }),
    ).toHaveFocus();
    fireEvent.click(ticket);
    expect(value.map(({ id }) => id)).toEqual([
      ...oldCards.map(({ id }) => id),
      "station",
      "ticket",
    ]);
    expect(chosen.queryByText("引用缺失")).toBeNull();
  },
);

it("fits one card-relation target and lets the editor supply creation", async () => {
  const create = vi.fn();
  const onRelationChange = vi.fn();
  const card: CardPickerCard = {
    id: "relation-target",
    name: "Sample character",
    kind: "character",
  };
  function RelationEditor() {
    const [selected, setSelected] = useState<CardPickerSelection[]>([
      { id: "old-target", missing: true },
    ]);
    return (
      <CardPicker
        label="Relation target"
        query=""
        onQueryChange={() => {}}
        results={[card]}
        selected={selected}
        maxSelections={1}
        onCreate={create}
        onSelectionChange={(cards) => {
          setSelected(cards);
          onRelationChange({ label: "Mentor", entity_id: cards[0]?.id });
        }}
      />
    );
  }
  const { container } = await show("en", <RelationEditor />);
  expect(screen.getByText("Missing reference")).toBeVisible();
  const newCard = screen.getByRole("button", { name: "Create a new card" });
  expect(newCard).toBeDisabled();
  const user = userEvent.setup();
  expect(
    screen.getByText("Choosing another card replaces this one."),
  ).toBeVisible();
  await user.click(screen.getByRole("button", { name: "Sample character" }));
  expect(screen.queryByText("Missing reference")).toBeNull();
  expect(onRelationChange).toHaveBeenCalledExactlyOnceWith({
    label: "Mentor",
    entity_id: card.id,
  });
  await user.click(
    screen.getByRole("button", { name: "Remove Sample character" }),
  );
  expect(screen.getByRole("searchbox")).toHaveFocus();
  await user.click(newCard);
  expect(create).toHaveBeenCalledOnce();
  await user.click(screen.getByRole("button", { name: "Sample character" }));
  expect(onRelationChange).toHaveBeenLastCalledWith({
    label: "Mentor",
    entity_id: card.id,
  });
  expect(newCard).toBeDisabled();
  expect(
    (await axe(container, { rules: { "color-contrast": { enabled: false } } }))
      .violations,
  ).toEqual([]);
});

it("shows caller descriptions and limits a composed Unicode search to 200 characters", async () => {
  const change = vi.fn();
  const market: CardPickerCard = {
    id: "market",
    kind: "place",
    name: "Old Station",
    description: "Near the market",
  };
  const docks: CardPickerCard = {
    id: "docks",
    kind: "place",
    name: "Old Station",
    description: "Also called the Dock Stop",
  };
  function Example() {
    const [query, setQuery] = useState("");
    const [selected, setSelected] = useState<CardPickerSelection[]>([]);
    return (
      <CardPicker
        label="Places"
        query={query}
        onQueryChange={(value) => {
          setQuery(value);
          change(value);
        }}
        results={[market, docks]}
        state="refreshing"
        selected={selected}
        maxSelections={2}
        onSelectionChange={setSelected}
      />
    );
  }
  await show("en", <Example />);
  expect(screen.getByText("Updating card results…")).toBeVisible();
  expect(
    screen.getByRole("button", { name: /Old Station Near the market/u }),
  ).toBeVisible();
  fireEvent.click(
    screen.getByRole("button", {
      name: /Old Station Also called the Dock Stop/u,
    }),
  );
  expect(
    screen.getByRole("button", {
      name: /Remove Old Station · Also called the Dock Stop/u,
    }),
  ).toBeVisible();
  const search = screen.getByRole("searchbox");
  const characters = "𠮷".repeat(200);
  fireEvent.compositionStart(search);
  fireEvent.change(search, { target: { value: characters + "文" } });
  expect(change).not.toHaveBeenCalled();
  fireEvent.compositionEnd(search);
  expect(change).toHaveBeenCalledExactlyOnceWith(characters);
  expect(search).toHaveValue(characters);
  expect(search).toHaveAccessibleDescription(
    "Search uses the first 200 characters.",
  );
});

it(
  "keeps a scene draft across caller-supplied pages, queries, and composition",
  { timeout: 20_000 },
  async () => {
    const searchRequest = vi.fn();
    const submit = vi.fn();
    const firstPage = Array.from(
      { length: 50 },
      (_, index): CardPickerCard => ({
        id: "page-one-" + index,
        name: "Figure " + index,
        kind: "character",
      }),
    );
    const sceneBook: CardPickerCard = {
      id: "reference",
      name: "Scene reference",
      kind: "lore",
    };
    function SceneCards() {
      const [selected, select] = useState<CardPickerSelection[]>([]);
      const [query, setQuery] = useState("");
      const [page, setPage] = useState(1);
      return (
        <form
          onSubmit={(event) => {
            event.preventDefault();
            submit();
          }}
        >
          <CardPicker
            label="Scene cards"
            query={query}
            onQueryChange={(text) => {
              searchRequest(text);
              setQuery(text);
              setPage(1);
            }}
            results={query ? [] : page === 1 ? firstPage : [sceneBook]}
            state={query === "load" ? "loading" : "ready"}
            selected={selected}
            maxSelections={3}
            onSelectionChange={select}
            paging={{
              page,
              onPrevious: page === 2 ? () => setPage(1) : undefined,
              onNext: page === 1 && !query ? () => setPage(2) : undefined,
            }}
          />
        </form>
      );
    }
    await show("en", <SceneCards />);
    const search = screen.getByRole("searchbox");
    search.focus();
    fireEvent.keyDown(search, { key: "ArrowDown" });
    const first = screen.getByRole("button", { name: "Figure 0" });
    expect(first).toHaveFocus();
    fireEvent.keyDown(first, { key: "End" });
    const last = screen.getByRole("button", { name: "Figure 49" });
    expect(last).toHaveFocus();
    fireEvent.click(last);
    const next = screen.getByRole("button", { name: "Next page" });
    next.focus();
    fireEvent.click(next);
    expect(screen.getByText("Page 2", { exact: true })).toHaveFocus();
    fireEvent.click(screen.getByRole("button", { name: "Scene reference" }));
    const chosen = within(screen.getByRole("list", { name: "Selected cards" }));
    const removals = chosen.getAllByRole("button");
    expect(removals[0]).toHaveAccessibleName("Remove Figure 49");
    expect(removals[1]).toHaveAccessibleName("Remove Scene reference");

    search.focus();
    fireEvent.compositionStart(search);
    fireEvent.change(search, { target: { value: "zh" } });
    const compositionKey = (key: string) =>
      new KeyboardEvent("keydown", {
        key,
        isComposing: true,
        bubbles: true,
        cancelable: true,
      });
    fireEvent(search, compositionKey("ArrowDown"));
    expect(fireEvent(search, compositionKey("Enter"))).toBe(true);
    expect(search).toHaveFocus();
    expect(search).toHaveValue("zh");
    expect(searchRequest).not.toHaveBeenCalled();
    expect(submit).not.toHaveBeenCalled();
    fireEvent.change(search, { target: { value: "场景" } });
    fireEvent.compositionEnd(search);
    expect(searchRequest.mock.calls).toEqual([["场景"]]);
    expect(screen.getByText("No cards match this search.")).toBeVisible();
    expect(chosen.getAllByRole("listitem")).toHaveLength(2);
    fireEvent.change(search, { target: { value: "load" } });
    expect(screen.getByText("Loading…")).toBeVisible();
    expect(chosen.getAllByRole("listitem")).toHaveLength(2);
    fireEvent.click(screen.getByRole("button", { name: "Clear search" }));
    expect(search).toHaveFocus();
    expect(searchRequest).toHaveBeenLastCalledWith("");
    expect(chosen.getAllByRole("listitem")).toHaveLength(2);
  },
);
