import { MemoryRouter } from "react-router";
import { AppFrame, HeaderAction } from "../../src/shell/AppFrame";
import { registerProjectHeaderAction } from "../../src/shell/navigation";
import { ProjectContext } from "../../src/shell/project-context";
import { ProjectPage } from "../../src/shared/ScreenLayout";

export function LookExample({ english }: { english: boolean }) {
  const label = (zh: string, en: string) => (english ? en : zh);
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
              <h1>{label("渡口", "The ferry landing")}</h1>
            </ProjectPage>
          </main>
        </AppFrame>
      </ProjectContext.Provider>
    </MemoryRouter>
  );
}
