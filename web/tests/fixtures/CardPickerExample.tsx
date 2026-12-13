import { useState } from "react";
import {
  CardPicker,
  type CardPickerCard,
  type CardPickerSelection,
} from "../../src/shared/CardPicker";
import { AccountPage } from "../../src/shared/ScreenLayout";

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
