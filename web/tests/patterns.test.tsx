// @vitest-environment jsdom
import "@testing-library/jest-dom/vitest";
import {
  act,
  cleanup,
  fireEvent,
  render,
  screen,
  waitFor,
  within,
} from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { useRef, useState } from "react";
import type { ReactNode } from "react";
import { MemoryRouter } from "react-router";
import { I18nextProvider } from "react-i18next";
import { afterEach, describe, expect, it, vi } from "vitest";
import { axe } from "vitest-axe";
import { ApiError } from "../src/api/errors";
import { AuthScreen } from "../src/shell/AuthScreen";
import { initializeI18n } from "../src/locales/i18n";
import { ActionMenu } from "../src/shared/ActionMenu";
import {
  DataTable,
  LabelValueList,
  Pagination,
  ReadOnlyList,
  SelectionList,
} from "../src/shared/Collection";
import { ConfirmDialog, Dialog, DraftDialog } from "../src/shared/Dialog";
import {
  CollapsibleSection,
  Field,
  FormSection,
  GrowingTextarea,
  SearchField,
  TagInput,
} from "../src/shared/Fields";
import { Notice } from "../src/shared/Notice";
import { EmptyState } from "../src/shared/RegionStates";
import {
  AccountPage,
  EditorFrame,
  ProjectPage,
  SubNavigation,
} from "../src/shared/ScreenLayout";

afterEach(cleanup);

it("opts in to compact account spacing and quiet pagination", async () => {
  const { container } = await show(
    "en",
    <>
      <AccountPage title="Regular" />
      <AccountPage title="Compact" compact>
        <Pagination page={2} quiet onPrevious={() => {}} />
      </AccountPage>
    </>,
  );
  const pages = container.querySelectorAll('[data-kind="account"]');
  expect(pages[0]).not.toHaveAttribute("data-compact");
  expect(pages[1]).toHaveAttribute("data-compact", "true");
  expect(screen.getByRole("navigation")).toHaveAttribute("data-quiet", "true");
  expect(screen.getByRole("button", { name: "Previous page" })).toBeEnabled();
});

it("can return focus to a replacement after a dialog closes", async () => {
  function Surface() {
    const [open, setOpen] = useState(false);
    const next = useRef<HTMLButtonElement>(null);
    return (
      <>
        <button type="button" onClick={() => setOpen(true)}>
          Open
        </button>
        <button type="button" ref={next}>
          Replacement
        </button>
        <Dialog
          open={open}
          onOpenChange={setOpen}
          title="Change"
          restoreFocus={() => next.current}
        />
      </>
    );
  }
  await show("en", <Surface />);
  const user = userEvent.setup();
  await user.click(screen.getByRole("button", { name: "Open" }));
  await user.keyboard("{Escape}");
  await waitFor(() =>
    expect(screen.getByRole("button", { name: "Replacement" })).toHaveFocus(),
  );
});

it("optionally gives a selection list one Tab stop and exposes row descriptions", async () => {
  const select = vi.fn();
  await show(
    "en",
    <>
      <button type="button">Before the list</button>
      <SelectionList
        label="Outline choices"
        keyboardNavigation
        rows={[
          {
            id: "first",
            title: "Chapter",
            description: "First book › Chapter",
          },
          {
            id: "second",
            title: "Chapter",
            description: "Second book › Chapter",
          },
        ]}
        onSelect={select}
      />
      <button type="button">After the list</button>
    </>,
  );
  const user = userEvent.setup();
  const first = screen.getByRole("button", {
    name: "Chapter",
    description: "First book › Chapter",
  });
  const second = screen.getByRole("button", {
    name: "Chapter",
    description: "Second book › Chapter",
  });
  await user.click(screen.getByRole("button", { name: "Before the list" }));
  await user.tab();
  expect(first).toHaveFocus();
  await user.keyboard("{ArrowDown}");
  expect(second).toHaveFocus();
  await user.keyboard("{Enter}");
  expect(select).toHaveBeenCalledExactlyOnceWith("second");
  await user.tab();
  expect(screen.getByRole("button", { name: "After the list" })).toHaveFocus();
});

it("can disable confirmation while leaving cancellation available", async () => {
  const confirm = vi.fn();
  await show(
    "en",
    <ConfirmDialog
      open
      title="Copy"
      confirmLabel="Create copy"
      confirmDisabled
      onOpenChange={() => {}}
      onConfirm={confirm}
    />,
  );
  expect(screen.getByRole("button", { name: "Create copy" })).toBeDisabled();
  expect(screen.getByRole("button", { name: "Cancel" })).toBeEnabled();
});

it("opts into a centered project page and outline row indentation", async () => {
  const onSelect = vi.fn();
  await show(
    "en",
    <ProjectPage title="Transfer" layout="centered">
      <SelectionList
        label="Outline nodes"
        layout="outline"
        selectedId="child"
        rows={[
          { id: "parent", title: "The river" },
          { id: "child", title: "The crossing", depth: 2 },
        ]}
        onSelect={onSelect}
      />
    </ProjectPage>,
  );
  expect(
    screen.getByRole("heading", { name: "Transfer" }).closest("[data-layout]"),
  ).toHaveAttribute("data-layout", "centered");
  const parent = screen.getByRole("button", { name: "The river" });
  const child = screen.getByRole("button", { name: "The crossing" });
  expect(parent.querySelectorAll("[aria-hidden]")).toHaveLength(0);
  expect(child.querySelectorAll('[aria-hidden="true"]')).toHaveLength(2);
  expect(child).toHaveAttribute("aria-current", "true");
  fireEvent.click(parent);
  expect(onSelect).toHaveBeenCalledExactlyOnceWith("parent");
});

async function show(locale: "en" | "zh-CN", children: ReactNode) {
  const language = await initializeI18n(locale);
  return render(
    <I18nextProvider i18n={language}>
      <MemoryRouter>
        <main lang={locale}>{children}</main>
      </MemoryRouter>
    </I18nextProvider>,
  );
}

async function accessible(root: HTMLElement) {
  expect(
    (await axe(root, { rules: { "color-contrast": { enabled: false } } }))
      .violations,
  ).toEqual([]);
}

it("opts into a centered project frame without changing the default frame", async () => {
  await show(
    "en",
    <>
      <ProjectPage title="Default project" />
      <ProjectPage title="Centered project" layout="centered" />
      <ProjectPage title="Full-height project" layout="centered" fill />
    </>,
  );
  expect(
    screen
      .getByRole("heading", { name: "Default project" })
      .closest("[data-kind]"),
  ).not.toHaveAttribute("data-layout");
  expect(
    screen
      .getByRole("heading", { name: "Centered project" })
      .closest("[data-kind]"),
  ).toHaveAttribute("data-layout", "centered");
  expect(
    screen
      .getByRole("heading", { name: "Centered project" })
      .closest("[data-kind]"),
  ).not.toHaveAttribute("data-fill");
  expect(
    screen
      .getByRole("heading", { name: "Full-height project" })
      .closest("[data-kind]"),
  ).toHaveAttribute("data-fill", "true");
});

it.each(["Cancel", "Escape", "Close"])(
  "asks before discarding text with %s",
  async (close) => {
    const discard = vi.fn(() => true);
    function Example() {
      const [open, setOpen] = useState(true);
      return (
        <DraftDialog
          title="Edit text"
          dirty
          discard={discard}
          open={open}
          onOpenChange={setOpen}
        >
          <textarea aria-label="Text" defaultValue="An unsaved sentence." />
        </DraftDialog>
      );
    }
    await show("en", <Example />);
    async function attemptClose() {
      if (close === "Escape") await userEvent.keyboard("{Escape}");
      else await userEvent.click(screen.getByRole("button", { name: close }));
      return within(
        await screen.findByRole("dialog", { name: "Discard these changes?" }),
      );
    }
    const confirmation = await attemptClose();
    expect(
      confirmation.getByRole("button", { name: "Keep editing" }),
    ).toHaveFocus();
    await userEvent.click(
      confirmation.getByRole("button", { name: "Keep editing" }),
    );
    expect(screen.getByRole("textbox", { name: "Text" })).toHaveValue(
      "An unsaved sentence.",
    );
    expect(discard).not.toHaveBeenCalled();
    const repeated = await attemptClose();
    await userEvent.click(
      repeated.getByRole("button", { name: "Discard changes" }),
    );
    expect(discard).toHaveBeenCalledOnce();
    expect(screen.queryByRole("dialog")).toBeNull();
  },
);

it("lets a controlled disclosure follow both external selection and activation", async () => {
  function Controlled() {
    const [open, setOpen] = useState(false);
    return (
      <>
        <button type="button" onClick={() => setOpen(true)}>
          Select item
        </button>
        <CollapsibleSection title="Item" open={open} onOpenChange={setOpen}>
          Details
        </CollapsibleSection>
      </>
    );
  }

  const user = userEvent.setup();
  await show("en", <Controlled />);
  const details = screen.getByText("Details").closest("details");
  expect(details).not.toHaveAttribute("open");
  await user.click(screen.getByRole("button", { name: "Select item" }));
  expect(details).toHaveAttribute("open");
  await user.tab();
  const summary = details?.querySelector("summary");
  expect(summary).toHaveFocus();
  await user.click(summary!);
  expect(details).not.toHaveAttribute("open");
});

it("applies compact account and table layouts only when requested", async () => {
  await show(
    "en",
    <>
      <AccountPage title="Normal">
        <DataTable
          caption="Normal table"
          rows={[]}
          columns={[]}
          rowId={String}
        />
      </AccountPage>
      <AccountPage compact title="Compact">
        <DataTable
          compact
          hideCaption
          caption="Compact table"
          rows={[]}
          columns={[]}
          rowId={String}
        />
      </AccountPage>
    </>,
  );
  const normal = screen.getByRole("table", { name: "Normal table" });
  const compact = screen.getByRole("table", { name: "Compact table" });
  expect(normal).not.toHaveAttribute("data-compact");
  expect(normal.closest("[data-kind]")).not.toHaveAttribute("data-compact");
  expect(compact).toHaveAttribute("data-compact", "true");
  expect(compact.querySelector("caption")).toHaveAttribute(
    "data-visually-hidden",
    "true",
  );
  expect(normal.querySelector("caption")).not.toHaveAttribute(
    "data-visually-hidden",
  );
  expect(compact.closest("[data-kind]")).toHaveAttribute(
    "data-compact",
    "true",
  );
});

describe.each(["en", "zh-CN"] as const)("shared patterns in %s", (locale) => {
  const label = (en: string, zh: string) => (locale === "en" ? en : zh);
  const long = "这是一段需要在较窄的窗口自然折行并保留全部内容的中文说明文字";
  const rows = [{ id: "one", title: long }];

  it("can mark the writing language of a list title", async () => {
    await show(
      locale,
      <SelectionList
        label="Writing"
        rows={[{ id: "one", title: long, language: "zh-CN" }]}
        onSelect={vi.fn()}
      />,
    );
    expect(screen.getByRole("button", { name: long })).toHaveAttribute(
      "lang",
      "zh-CN",
    );
  });

  it("opts only the compact list into compact presentation", async () => {
    const stamped = [{ ...rows[0]!, stamp: "A" }];
    await show(
      locale,
      <>
        <SelectionList label="Default" rows={stamped} />
        <SelectionList label="Compact" rows={stamped} density="compact" />
      </>,
    );
    const regular = screen.getByRole("region", { name: "Default" });
    const compact = screen.getByRole("region", { name: "Compact" });
    expect(within(regular).getByRole("list")).toHaveAttribute(
      "data-density",
      "regular",
    );
    expect(within(compact).getByRole("list")).toHaveAttribute(
      "data-density",
      "compact",
    );
    expect(within(compact).getByText("A")).toHaveAttribute(
      "aria-hidden",
      "true",
    );
  });

  it("keeps selection separate from row actions and shows real page directions", async () => {
    const choose = vi.fn();
    const remove = vi.fn();
    const next = vi.fn();
    const { container } = await show(
      locale,
      <SelectionList
        label={label("Items", "条目")}
        rows={rows.map((row) => ({
          ...row,
          actions: (
            <button type="button" onClick={remove}>
              {label("Remove", "删除")}
            </button>
          ),
        }))}
        selectedId="one"
        onSelect={choose}
        paging={{ page: 1, onNext: next }}
        state="refreshing"
      />,
    );
    const user = userEvent.setup();
    const selected = screen.getByRole("button", { name: long });
    expect(selected).toHaveAttribute("aria-current", "true");
    expect(screen.getByRole("region")).toHaveAttribute("aria-busy", "true");
    await user.tab();
    await user.keyboard("{Enter}");
    expect(choose).toHaveBeenCalledWith("one");
    await user.tab();
    await user.keyboard(" ");
    expect(remove).toHaveBeenCalledOnce();
    expect(choose).toHaveBeenCalledOnce();
    expect(
      screen.queryByRole("button", { name: label("Previous page", "上一页") }),
    ).toBeNull();
    await user.tab();
    await user.keyboard("{Enter}");
    expect(next).toHaveBeenCalledOnce();
    await accessible(container);
  });

  it("shows empty collection states and preserves backward paging", async () => {
    const previous = vi.fn();
    const emptyText = label("Nothing to show yet.", "暂无内容。");
    const { container } = await show(
      locale,
      <>
        <SelectionList
          label={label("Empty list", "空列表")}
          rows={[]}
          onSelect={vi.fn()}
          paging={{ page: 2, onPrevious: previous }}
        />
        <DataTable
          caption={label("Empty table", "空表格")}
          rows={[] as typeof rows}
          rowId={(row) => row.id}
          columns={[
            {
              id: "title",
              label: label("Name", "名称"),
              cell: (row) => row.title,
            },
          ]}
        />
      </>,
    );
    expect(screen.getAllByText(emptyText)).toHaveLength(2);
    await userEvent.click(
      screen.getByRole("button", { name: label("Previous page", "上一页") }),
    );
    expect(previous).toHaveBeenCalledOnce();
    await accessible(container);
  });

  it("provides semantic table headers, a named empty state, notices and page frames", async () => {
    const name = label("Record preview", "记录预览");
    const { container } = await show(
      locale,
      <>
        <ProjectPage
          title={label("Project", "项目")}
          sidebar={<p>{long}</p>}
          state="loading"
        >
          <button type="button">Hidden while loading</button>
        </ProjectPage>
        <AccountPage
          title={label("Account", "账号")}
          state="refreshing"
          subNavigation={
            <SubNavigation
              label={label("Account sections", "账号分区")}
              items={[{ href: "#records", label: name, current: true }]}
            />
          }
        >
          <DataTable
            caption={name}
            rows={rows}
            rowId={(row) => row.id}
            columns={[
              {
                id: "title",
                label: label("Name", "名称"),
                cell: (row) => row.title,
                kind: "rowHeader",
              },
              {
                id: "count",
                label: label("Count", "数量"),
                cell: () => "2",
                kind: "number",
              },
            ]}
          />
          <Notice>{long}</Notice>
          <Notice tone="success">
            {label("Saved successfully", "保存成功")}
          </Notice>
          <Notice tone="warning">
            {label("A change needs review", "有一项修改待检查")}
          </Notice>
          <EmptyState
            heading="h2"
            illustrated
            title={label("Nothing here", "这里暂无内容")}
            description={long}
            actions={
              <button type="button">
                {label("Create a record", "创建记录")}
              </button>
            }
          />
        </AccountPage>
      </>,
    );
    expect(screen.getByRole("table", { name })).toBeVisible();
    expect(screen.getAllByRole("columnheader")).toHaveLength(2);
    expect(screen.getByRole("rowheader", { name: long })).toBeVisible();
    expect(screen.getByRole("link", { name })).toHaveAttribute(
      "aria-current",
      "page",
    );
    expect(screen.getByRole("alert")).toHaveTextContent(
      label("A change needs review", "有一项修改待检查"),
    );
    expect(screen.getAllByRole("status")).toHaveLength(3);
    expect(
      screen.queryByRole("button", { name: "Hidden while loading" }),
    ).toBeNull();
    expect(container.querySelector("img")).toHaveAttribute("alt", "");
    await accessible(container);
  });

  it("associates field errors, saves by keyboard outside composition, and opens a disclosure", async () => {
    const save = vi.fn();
    const retry = vi.fn();
    const field = label("Name", "名称");
    const title = label("Additional fields", "附加字段");
    const { container } = await show(
      locale,
      <EditorFrame
        title={label("Edit", "编辑")}
        status={{ state: "failed", reason: long, onRetry: retry }}
        onSave={save}
      >
        <FormSection title={label("Details", "基本信息")}>
          <Field
            label={field}
            error={long}
            control={(props) => <input {...props} />}
          />
        </FormSection>
        <CollapsibleSection
          title={title}
          summary={label("One note", "一条备注")}
        >
          <p>{long}</p>
        </CollapsibleSection>
      </EditorFrame>,
    );
    expect(screen.getByRole("status")).toHaveTextContent(long);
    const input = screen.getByRole("textbox", { name: field });
    expect(input).toHaveAccessibleDescription(long);
    expect(input).toHaveAttribute("aria-invalid", "true");
    fireEvent.compositionStart(input);
    fireEvent.keyDown(input, { key: "s", ctrlKey: true });
    expect(save).not.toHaveBeenCalled();
    fireEvent.compositionEnd(input);
    fireEvent.keyDown(input, { key: "s", ctrlKey: true });
    expect(save).toHaveBeenCalledOnce();
    const disclosure = screen.getByText(title).closest("summary");
    expect(disclosure).not.toBeNull();
    if (disclosure) await userEvent.click(disclosure);
    expect(disclosure?.parentElement).toHaveAttribute("open");
    await accessible(container);
  });

  it("search clears back to the field, and tags handle Enter, composition and keyboard removal", async () => {
    function Fields() {
      const [query, setQuery] = useState(long);
      const [tags, setTags] = useState<string[]>([]);
      const [draft, setDraft] = useState("");
      return (
        <>
          <SearchField
            label={label("Search records", "搜索记录")}
            value={query}
            onChange={setQuery}
          />
          <TagInput
            label={label("Labels", "标签")}
            tags={tags}
            draft={draft}
            onDraftChange={setDraft}
            onChange={setTags}
          />
        </>
      );
    }
    const { container } = await show(locale, <Fields />);
    const user = userEvent.setup();
    const search = screen.getByRole("searchbox");
    await user.tab();
    expect(search).toHaveFocus();
    await user.tab();
    await user.keyboard("{Enter}");
    expect(search).toHaveFocus();
    expect(search).toHaveValue("");
    const input = screen.getByRole("textbox");
    fireEvent.change(input, { target: { value: long } });
    fireEvent.compositionStart(input);
    fireEvent.keyDown(input, { key: "Enter" });
    expect(screen.queryByRole("list")).toBeNull();
    fireEvent.compositionEnd(input);
    input.focus();
    await user.keyboard("{Enter}");
    const remove = within(screen.getByRole("list")).getByRole("button");
    expect(remove).toHaveAccessibleName(
      label("Remove tag ", "移除标签 ") + long,
    );
    remove.focus();
    await user.keyboard(" ");
    expect(input).toHaveFocus();
    expect(screen.queryByRole("list")).toBeNull();
    fireEvent.change(input, { target: { value: "Draft" } });
    await user.keyboard("{Enter}");
    fireEvent.change(input, { target: { value: "DRAFT" } });
    expect(
      screen.getByRole("button", { name: label("Add tag", "添加标签") }),
    ).toBeDisabled();
    expect(input).toHaveValue("DRAFT");
    await accessible(container);
  });

  it("uses read-only titles and labels, and counts Unicode characters", async () => {
    const change = vi.fn();
    const { container } = await show(
      locale,
      <>
        <EditorFrame title={label("History", "历史记录")}>
          <ReadOnlyList
            label={label("Versions", "版本")}
            rows={[{ id: "previous", title: long }]}
          />
          <LabelValueList
            items={[
              {
                id: "author",
                label: label("Author", "作者"),
                value: "Sample writer",
              },
            ]}
          />
        </EditorFrame>
        <Field
          label={label("Note", "说明")}
          control={(props) => (
            <GrowingTextarea
              {...props}
              value="中文🖋"
              onChange={change}
              limit={10}
            />
          )}
        />
      </>,
    );
    expect(screen.getByText(long)).toBeVisible();
    expect(screen.queryByRole("button")).toBeNull();
    expect(screen.queryByRole("status")).toBeNull();
    expect(container.querySelector("dt")).toHaveTextContent(
      label("Author", "作者"),
    );
    expect(container.querySelector("dd")).toHaveTextContent("Sample writer");
    const textarea = screen.getByRole("textbox", {
      name: label("Note", "说明"),
    });
    expect(textarea).toHaveAccessibleDescription(
      label("3 / 10 characters", "3 / 10 个字符"),
    );
    fireEvent.change(textarea, { target: { value: "另一段中文" } });
    expect(change).toHaveBeenCalledWith("另一段中文");
    await accessible(container);
  });

  it("keeps unavailable menu entries readable and returns focus after Escape", async () => {
    const chosen = vi.fn();
    const menuLabel = label("Actions", "操作");
    const { container } = await show(
      locale,
      <ActionMenu
        label={menuLabel}
        actions={[
          {
            id: "open",
            label: label("Open entry", "打开条目"),
            onSelect: chosen,
            current: true,
          },
          {
            id: "blocked",
            label: label("Move entry", "移动条目"),
            disabledReason: long,
          },
        ]}
      />,
    );
    const user = userEvent.setup();
    await user.tab();
    await user.keyboard("{ArrowUp}");
    const unavailable = screen.getByRole("menuitem", {
      name: label("Move entry", "移动条目"),
    });
    expect(unavailable).toHaveFocus();
    expect(unavailable).toHaveAccessibleDescription(long);
    await user.keyboard("{Enter}");
    expect(chosen).not.toHaveBeenCalled();
    await user.keyboard("{ArrowDown}");
    expect(screen.getByRole("menuitem", { current: true })).toHaveFocus();
    await accessible(container);
    await user.keyboard("{Escape}");
    expect(screen.getByRole("button", { name: menuLabel })).toHaveFocus();
  });

  it("names modal dialogs, focuses the safe confirmation control and returns to the opener", async () => {
    const confirmAction = vi.fn();
    function Dialogs() {
      const [normal, setNormal] = useState(false);
      const [confirm, setConfirm] = useState(false);
      return (
        <>
          <Dialog
            open={normal}
            onOpenChange={setNormal}
            title={label("Details", "详细信息")}
            description={long}
            trigger={
              <button type="button">
                {label("Open details", "打开详细信息")}
              </button>
            }
          />
          <ConfirmDialog
            open={confirm}
            onOpenChange={setConfirm}
            title={label("Remove record?", "删除记录？")}
            description={long}
            trigger={
              <button type="button">
                {label("Remove record", "删除记录")}
              </button>
            }
            confirmLabel={label("Confirm removal", "确认删除")}
            destructive
            onConfirm={confirmAction}
          />
        </>
      );
    }
    await show(locale, <Dialogs />);
    const user = userEvent.setup();
    const opener = screen.getByRole("button", {
      name: label("Open details", "打开详细信息"),
    });
    await user.click(opener);
    const details = screen.getByRole("dialog", {
      name: label("Details", "详细信息"),
    });
    expect(details).toHaveAccessibleDescription(long);
    await accessible(details);
    await user.keyboard("{Escape}");
    await vi.waitFor(() => expect(opener).toHaveFocus());
    const remove = screen.getByRole("button", {
      name: label("Remove record", "删除记录"),
    });
    await user.click(remove);
    const confirmation = screen.getByRole("dialog", {
      name: label("Remove record?", "删除记录？"),
    });
    expect(
      within(confirmation).getByRole("button", {
        name: label("Cancel", "取消"),
      }),
    ).toHaveFocus();
    await accessible(confirmation);
    await user.keyboard("{Escape}");
    await vi.waitFor(() => expect(remove).toHaveFocus());
    expect(confirmAction).not.toHaveBeenCalled();
  });
});

it("labels a section table and its collapsed detail table", async () => {
  const columns = [
    {
      id: "name",
      label: "Name",
      kind: "rowHeader" as const,
      cell: (name: string) => name,
    },
  ];
  await show(
    "en",
    <>
      <DataTable
        caption="By model"
        captionStyle="section"
        columns={columns}
        rows={["Sample model"]}
        rowId={(name) => name}
        rowHeaderWeight="normal"
      />
      <CollapsibleSection title="Run details" emphasis>
        <DataTable
          caption="Individual calls"
          captionStyle="hidden"
          columns={columns}
          rows={["First call"]}
          rowId={(name) => name}
        />
      </CollapsibleSection>
    </>,
  );
  expect(
    within(screen.getByRole("table", { name: "By model" })).getByRole(
      "rowheader",
      { name: "Sample model" },
    ),
  ).toBeVisible();
  const summary = screen.getByText("Run details");
  const disclosure = summary.closest("details");
  expect(disclosure).not.toHaveAttribute("open");
  await userEvent.click(summary);
  expect(disclosure).toHaveAttribute("open");
  expect(screen.getByRole("table", { name: "Individual calls" })).toBeVisible();
});

it("unlocks confirmation after a void handler's request fails", async () => {
  let failRequest = () => {};
  const attempt = vi.fn();
  function RequestDialog() {
    const [open, setOpen] = useState(true);
    const [busy, setBusy] = useState(false);
    const [failed, setFailed] = useState(false);
    function submit() {
      attempt();
      setFailed(false);
      setBusy(true);
      void new Promise<void>((_, reject) => {
        failRequest = () => reject(new Error("Request failed"));
      }).catch(() => {
        setFailed(true);
        setBusy(false);
      });
    }
    return (
      <ConfirmDialog
        open={open}
        onOpenChange={setOpen}
        title="Remove record?"
        confirmLabel="Remove"
        busy={busy}
        onConfirm={submit}
      >
        {failed && <p role="alert">Request failed</p>}
      </ConfirmDialog>
    );
  }

  await show("en", <RequestDialog />);
  const user = userEvent.setup();
  const dialog = screen.getByRole("dialog");
  const confirm = within(dialog).getByRole("button", { name: "Remove" });
  const cancel = within(dialog).getByRole("button", { name: "Cancel" });
  const close = within(dialog).getByRole("button", { name: "Close" });
  await user.click(confirm);
  expect(cancel).toBeDisabled();
  expect(close).toBeDisabled();
  await user.keyboard("{Escape}");
  expect(dialog).toBeVisible();

  await act(async () => failRequest());
  expect(screen.getByRole("alert")).toHaveTextContent("Request failed");
  expect(cancel).toBeEnabled();
  expect(close).toBeEnabled();
  expect(confirm).not.toHaveAttribute("aria-disabled");
  await user.click(confirm);
  expect(attempt).toHaveBeenCalledTimes(2);
  await act(async () => failRequest());
  await user.keyboard("{Escape}");
  expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
});

// The server's minimum-length validation should name the specific password field.
it("names the minimum length for a new password in Chinese", async () => {
  const submit = vi.fn(() =>
    Promise.reject(
      new ApiError(422, "validation_failed", "Invalid", {
        errors: [{ field: "body.new_password", type: "too_short" }],
      }),
    ),
  );
  await show("zh-CN", <AuthScreen mode="password" submit={submit} />);
  const button = screen.getByRole("button", { name: "修改密码" });
  await userEvent.click(button);
  const field = screen.getByLabelText("新密码");
  expect(await screen.findByRole("alert")).toHaveTextContent(
    "新密码至少需要 10 个字符",
  );
  expect(field).toHaveAccessibleDescription("新密码至少需要 10 个字符");
});
