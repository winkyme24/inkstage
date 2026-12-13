import { useState } from "react";
import { MemoryRouter } from "react-router";
import { AppFrame, HeaderAction } from "../../src/shell/AppFrame";
import { registerProjectHeaderAction } from "../../src/shell/navigation";
import { ProjectContext } from "../../src/shell/project-context";
import { Field, GrowingTextarea } from "../../src/shared/Fields";
import { EditorFrame, ProjectPage } from "../../src/shared/ScreenLayout";
import { PinToggle, StateSelect } from "../../src/shared/VisualPieces";

export function LookExample({ english }: { english: boolean }) {
  const label = (zh: string, en: string) => (english ? en : zh);
  const [title, setTitle] = useState(label("渡口", "The ferry landing"));
  const [body, setBody] = useState(
    label("雨停后，渡船回来了。", "The ferry returned after the rain."),
  );
  const [state, setState] = useState<"fixed" | "rough" | "open">("fixed");
  const [pinned, setPinned] = useState(true);
  const project = {
    id: "example",
    name: label("河岸笔记", "River Notes"),
    writing_language: english ? "en" : "zh-CN",
    created_at: "2026-01-01T00:00:00Z",
    updated_at: "2026-01-01T00:00:00Z",
  };
  registerProjectHeaderAction({
    id: "test-capture",
    order: 1,
    Component: () => (
      <HeaderAction>{label("＋ 记点子", "+ Add idea")}</HeaderAction>
    ),
  });
  return (
    <MemoryRouter initialEntries={["/p/example"]}>
      <ProjectContext.Provider value={project}>
        <AppFrame
          projectLabel={project.name}
          signOut={<button type="button">{label("退出", "Sign out")}</button>}
        >
          <main id="main" tabIndex={-1}>
            <ProjectPage
              layout="outline"
              sidebar={<h2>{label("脉络", "Outline")}</h2>}
            >
              <EditorFrame
                title={title}
                status={{ state: "saved" }}
                metadata={{
                  path: <span>{label("第二卷 ›", "Volume two ›")}</span>,
                  state: <StateSelect state={state} onChange={setState} />,
                  pin: <PinToggle pinned={pinned} onChange={setPinned} />,
                }}
              >
                <Field
                  label={label("标题", "Title")}
                  variant="compact"
                  control={(props) => (
                    <GrowingTextarea
                      {...props}
                      value={title}
                      onChange={setTitle}
                      variant="title"
                    />
                  )}
                />
                <Field
                  label={label("正文", "Body")}
                  variant="ruled"
                  control={(props) => (
                    <GrowingTextarea
                      {...props}
                      value={body}
                      onChange={setBody}
                      variant="ruled"
                      rows={4}
                      limit={4000}
                    />
                  )}
                />
                <Field
                  label={label("用意", "Purpose")}
                  variant="ruled"
                  control={(props) => (
                    <GrowingTextarea
                      {...props}
                      value=""
                      onChange={() => {}}
                      variant="ruled"
                    />
                  )}
                />
              </EditorFrame>
            </ProjectPage>
          </main>
        </AppFrame>
      </ProjectContext.Provider>
    </MemoryRouter>
  );
}
