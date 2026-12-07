# Task 015 — Export and import hardening

> 中文摘要：任务 010 的三处加固。导入的记录数设上限；`created_at` 限定在 1970 年到当前时间之间（极端值现在会导致 500）；Markdown 导出不再给每个标点加反斜杠、不再把多段文字压成一行，只转义真正会改变格式的字符，长字段保留段落。依据 PR #34 的架构师终审。

**Prerequisite:** Task 010 merged. Independent of Tasks 013 and 014; runs in parallel with them. **No migration.** Read `AGENTS.md` and the Task 010 code (`app/services/bundle_data.py`, `bundle_import.py`, `bundle_markdown.py`) first; the reasons are in the architect's review on PR #34.

**Review:** coordinator review only.

## Scope

Each item its own commit.

### 1. Record counts in a bundle

Limits on the `Bundle` model (Pydantic `max_length` on the lists):

| List | Maximum |
| --- | --- |
| `entities` | 5 000 |
| `entity_revisions` | 20 000 |
| `outline_nodes` | 5 000 |
| `ideas` | 5 000 |
| `rules` | 200 |

Over a limit → `validation_failed` on that list's path, before anything is written.

### 2. `created_at` range

On `Record`: an imported `created_at` must be no earlier than `1970-01-01T00:00:00Z` and no later than the current time (UTC, checked at validation). Otherwise `validation_failed` on that field. Today an extreme value such as `0001-01-01T00:00:00+14:00` overflows when converted to UTC and answers 500.

### 3. Lighter Markdown escaping

`inline()` escapes `. - ( ) ! + _ #` everywhere and joins multi-line fields into one line. Replace it:
- **Escape only what changes the structure.** At the start of a line: `#`, `-`, `+`, `>`, and a number followed by `.` or `)` (an ordered-list marker). Anywhere in a line: `*`, `_`, `` ` ``, `[`, `<`. Nothing else, so ordinary text such as 「第1.章」 or 「(注)」 comes out as written.
- **Keep paragraphs in long fields** (theme, idea text, node body and purpose, card summary, background, persona, true self, free-text fields …): write the first line after the label and every following line indented as a continuation of the same list item, with blank lines between paragraphs kept. Short fields (names, titles, tags) stay on one line.
- The output must still be valid Markdown that renders each card, node and idea as before.

## Tests required

- Each list one over its limit → 422 on that path, nothing written; at the limit → accepted (use cheap minimal records).
- `created_at` of `"0001-01-01T00:00:00+14:00"` → 422, not 500; a future time → 422; `1970-01-01T00:00:00Z` and a normal past time accepted.
- A node titled 「第1.章」 exports with no backslash.
- An idea whose text has two paragraphs exports as two paragraphs (a blank line between them inside the same list item).
- A title starting with `#`, a line starting with `1. `, and text containing `*` and `[` are escaped so they render as text.
- Existing export and import tests keep passing.

## Acceptance criteria

CI green on both databases. No migration.

## Out of scope

Anything else in export or import.
