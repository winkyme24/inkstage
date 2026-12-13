import { useState } from "react";
import {
  CardPicker,
  type CardPickerCard,
  type CardPickerSelection,
} from "../../src/shared/CardPicker";
import { AccountPage } from "../../src/shared/ScreenLayout";
import { Dialog } from "../../src/shared/Dialog";

const pickerLongName =
  "沿着山城旧站一路延伸直到雨水汇入河道之前的那段非常长的街道名称";
const cards: CardPickerCard[] = [
  { id: "long-place", kind: "place", name: pickerLongName },
  { id: "writer", kind: "character", name: "巡路人" },
  { id: "map", kind: "item", name: "路网图" },
];

export function CardPickerExample() {
  const [page, setPage] = useState(1);
  const [query, setQuery] = useState("");
  const [selected, select] = useState<CardPickerSelection[]>([
    { id: "gone", name: "旧车票", missing: true },
  ]);
  const [created, setCreated] = useState(false);
  return (
    <main>
      <AccountPage title="卡片选择器">
        <CardPicker
          label="节点卡片"
          query={query}
          onQueryChange={(text) => {
            setQuery(text);
            setPage(1);
          }}
          results={(page === 1 ? cards.slice(0, 2) : cards.slice(2)).filter(
            (card) => card.name.includes(query),
          )}
          paging={{
            page,
            onNext: page === 1 && !query ? () => setPage(2) : undefined,
            onPrevious: page === 2 ? () => setPage(1) : undefined,
          }}
          selected={selected}
          onSelectionChange={select}
          maxSelections={2}
          onCreate={() => setCreated(true)}
        />
        {created && <p role="status">页面已收到新建卡片操作</p>}
      </AccountPage>
    </main>
  );
}

const longPage = Array.from({ length: 50 }, (_, index): CardPickerCard => ({
  id: `fixture-card-${index + 1}`,
  kind: "character",
  name: `Fixture card ${index + 1}`,
}));

const longSelection = longPage.slice(0, 30).map((card) => ({
  ...card,
  name: `${card.name} — The old station beyond the hills where the water meets the river`,
}));

export function CardPickerDialogExample({ many = false }: { many?: boolean }) {
  const [open, setOpen] = useState(false);
  const [query, setQuery] = useState("");
  const [selected, select] = useState<CardPickerSelection[]>(
    many ? longSelection : [],
  );
  const cards = many ? [...longSelection, ...longPage.slice(30)] : longPage;
  return (
    <main>
      <Dialog
        title="Choose cards for a scene"
        trigger={<button type="button">Open the card picker</button>}
        open={open}
        onOpenChange={setOpen}
      >
        <CardPicker
          label="Scene cards"
          query={query}
          onQueryChange={setQuery}
          results={cards.filter(({ name }) =>
            name.toLowerCase().includes(query.toLowerCase()),
          )}
          selected={selected}
          onSelectionChange={select}
          maxSelections={many ? 30 : 2}
        />
      </Dialog>
    </main>
  );
}
