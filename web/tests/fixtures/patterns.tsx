import { useState } from "react";
import { createRoot } from "react-dom/client";
import { I18nextProvider } from "react-i18next";
import { initializeI18n } from "../../src/locales/i18n";
import { ActionMenu } from "../../src/shared/ActionMenu";
import { DataTable, SelectionList } from "../../src/shared/Collection";
import { ConfirmDialog, Dialog } from "../../src/shared/Dialog";
import {
  CollapsibleSection,
  Field,
  FormSection,
  SearchField,
  TagInput,
} from "../../src/shared/Fields";
import { Notice } from "../../src/shared/Notice";
import { EmptyState } from "../../src/shared/RegionStates";
import {
  AccountPage,
  EditorFrame,
  ProjectPage,
  SubNavigation,
} from "../../src/shared/ScreenLayout";
import "../../src/styles/tokens.css";
import "../../src/styles/base.css";
import "./patterns.css";

const params = new URL(location.href).searchParams;
const en = params.get("lang") === "en";
const loading = params.has("loading");
document.documentElement.lang = en ? "en" : "zh-CN";
const label = (zh: string, english: string) => (en ? english : zh);
const rows = [
  {
    id: "one",
    stamp: label("城", "C"),
    title: label(
      "山城旧站与周围街道的完整记录",
      "The old station and the surrounding streets",
    ),
    description: label("地点 · 新整理的条目", "Place · Newly catalogued"),
  },
  {
    id: "two",
    stamp: label("桥", "B"),
    title: label(
      "一座下雨时仍然会开放的木桥",
      "A wooden bridge that stays open in the rain",
    ),
    description: label("地点 · 有附注", "Place · Includes notes"),
  },
];

function Gallery() {
  const [selected, select] = useState("one");
  const [page, setPage] = useState(1);
  const [query, search] = useState("");
  const [tags, setTags] = useState([label("资料整理", "Research")]);
  const [saved, save] = useState(false);
  const [dialog, setDialog] = useState(false);
  const [confirm, setConfirm] = useState(false);
  const [removed, setRemoved] = useState(false);
  return (
    <main>
      <AccountPage
        title={label("共用页面组件", "Shared screen patterns")}
        state={loading ? "loading" : "ready"}
        actions={
          <>
            <Dialog
              open={dialog}
              onOpenChange={setDialog}
              title={label("编辑补充信息", "Edit additional information")}
              wide
              description={label(
                "确认这些字段后再继续。",
                "Check these fields before continuing.",
              )}
              trigger={
                <button type="button">
                  {label("打开对话框", "Open dialog")}
                </button>
              }
              actions={
                <button type="button" onClick={() => setDialog(false)}>
                  {label("完成", "Done")}
                </button>
              }
            >
              <FormSection
                title={label("基本信息", "Basic details")}
                columns={2}
              >
                <Field
                  label={label("标题", "Title")}
                  control={(props) => (
                    <input {...props} defaultValue={rows[0]?.title} />
                  )}
                />
                <Field
                  label={label("一句说明", "Short note")}
                  control={(props) => (
                    <textarea
                      {...props}
                      defaultValue={label(
                        "这是一段足够长的中文说明，用于检查在窄窗口内能自然换行并保持操作可用。",
                        "A long note wraps naturally whenever the dialog becomes narrow.",
                      )}
                    />
                  )}
                />
              </FormSection>
            </Dialog>
            <ConfirmDialog
              open={confirm}
              onOpenChange={setConfirm}
              destructive
              trigger={
                <button type="button">
                  {label("删除条目", "Remove item")}
                </button>
              }
              title={label("删除这条记录？", "Remove this record?")}
              description={label(
                "删除后，这条记录不会继续显示在列表里。",
                "The record will no longer appear in the list.",
              )}
              confirmLabel={label("确认删除", "Confirm removal")}
              onConfirm={() => {
                setRemoved(true);
                setConfirm(false);
              }}
            />
          </>
        }
        subNavigation={
          <SubNavigation
            label={label("工作区导航", "Workspace navigation")}
            items={[
              {
                label: label("工作区", "Workspace"),
                href: "#workspace",
                current: true,
              },
              {
                label: label("结果与空白状态", "Results and empty states"),
                href: "#results",
              },
            ]}
          />
        }
      >
        <div className="review-columns" id="workspace">
          <section aria-label={label("选择与翻页", "Selection and paging")}>
            <h2>{label("选择与翻页", "Selection and paging")}</h2>
            <SearchField
              label={label("搜索条目", "Search entries")}
              value={query}
              onChange={search}
            />
            <SelectionList
              label={label("可用条目", "Available entries")}
              rows={rows
                .filter(
                  (row) =>
                    row.title.includes(query) && !(removed && row.id === "one"),
                )
                .map((row) => ({
                  ...row,
                  meta: (
                    <time dateTime="2026-12-13">{label("今天", "Today")}</time>
                  ),
                }))}
              selectedId={selected}
              onSelect={select}
              paging={{
                page,
                onPrevious: page > 1 ? () => setPage(1) : undefined,
                onNext: page === 1 ? () => setPage(2) : undefined,
              }}
              empty={
                <EmptyState
                  heading="h3"
                  title={label("没有匹配的条目", "No matches")}
                  description={label(
                    "可以修改或清空搜索条件。",
                    "Change or clear the search to see more.",
                  )}
                />
              }
            />
          </section>
          <EditorFrame
            title={label("编辑与保存", "Editing and saving")}
            status={
              saved
                ? { state: "saved" }
                : {
                    state: "unsaved",
                    reason: label("修改等候保存", "Changes are waiting"),
                    onRetry: () => save(true),
                  }
            }
            onSave={() => save(true)}
            actions={
              <ActionMenu
                align="end"
                label={label("更多操作", "More actions")}
                actions={[
                  {
                    id: "edit",
                    label: label("编辑", "Edit"),
                    current: true,
                    onSelect: () => setDialog(true),
                  },
                  {
                    id: "move",
                    label: label("移动记录", "Move record"),
                    disabledReason: label(
                      "需要先选择一个有权限的目标位置。",
                      "Choose a destination you can edit first.",
                    ),
                  },
                  {
                    id: "remove",
                    label: label("删除", "Delete"),
                    destructive: true,
                    onSelect: () => setConfirm(true),
                  },
                ]}
              />
            }
          >
            <FormSection title={label("记录信息", "Record details")}>
              <Field
                label={label("显示名称", "Display name")}
                hint={label("在列表中显示。", "Shown in the list.")}
                control={(props) => (
                  <input {...props} defaultValue={rows[0]?.title} />
                )}
              />
              <TagInput
                label={label("标签", "Tags")}
                tags={tags}
                onChange={setTags}
              />
            </FormSection>
            <CollapsibleSection
              title={label("附加字段", "Additional fields")}
              summary={label("有一项来源信息", "One source note")}
            >
              <Field
                label={label("来源说明", "Source note")}
                manuscript
                control={(props) => <textarea {...props} />}
              />
            </CollapsibleSection>
          </EditorFrame>
        </div>
        <div id="results" className="review-columns">
          <DataTable
            caption={label("记录预览", "Record preview")}
            rows={rows}
            rowId={(row) => row.id}
            columns={[
              {
                id: "title",
                kind: "rowHeader",
                label: label("名称", "Name"),
                cell: (row) => row.title,
              },
              {
                id: "note",
                label: label("说明", "Description"),
                cell: (row) => row.description,
              },
              {
                id: "count",
                kind: "number",
                label: label("数量", "Count"),
                cell: () => "2",
              },
            ]}
          />
          <section aria-label={label("提示", "Notices")}>
            <Notice>{label("列表已更新。", "The list was updated.")}</Notice>
            <Notice tone="success">
              {label("文档已保存。", "The document was saved.")}
            </Notice>
            <Notice tone="warning">
              {label("有一项需要作者确认。", "One item needs confirmation.")}
            </Notice>
          </section>
        </div>
        <EmptyState
          heading="h2"
          illustrated
          title={label("还没有归档记录", "No archived records yet")}
          description={label(
            "归档后的记录会显示在此处。",
            "Archived records appear here.",
          )}
          actions={
            <a href="#workspace">{label("返回工作区", "Back to workspace")}</a>
          }
        />
      </AccountPage>
      {loading && (
        <ProjectPage
          title={label("项目工作区", "Project workspace")}
          sidebar={<span />}
          state="loading"
        />
      )}
    </main>
  );
}

const language = await initializeI18n(en ? "en" : "zh-CN");
createRoot(document.getElementById("root")!).render(
  <I18nextProvider i18n={language}>
    <Gallery />
  </I18nextProvider>,
);
