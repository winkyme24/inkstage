import { useState } from "react";
import { MemoryRouter } from "react-router";
import { PrimaryLink, QuietAction } from "../../src/shared/Actions";
import { SelectionList } from "../../src/shared/Collection";
import { AppFrame, HeaderAction } from "../../src/shell/AppFrame";
import {
  registerNavigation,
  registerProjectHeaderAction,
} from "../../src/shell/navigation";
import { useTranslation } from "react-i18next";
import { ProjectContext } from "../../src/shell/project-context";
import { Field, GrowingTextarea } from "../../src/shared/Fields";
import { EmptyState } from "../../src/shared/RegionStates";
import { SavedReceipt, useSavedReceipt } from "../../src/shared/SavedReceipt";
import {
  AccountPage,
  EditorFrame,
  ProjectPage,
} from "../../src/shared/ScreenLayout";
import {
  CardStamp,
  CoverSwitch,
  FoldingDetails,
  PinToggle,
  StateSelect,
} from "../../src/shared/VisualPieces";

export function LookExample({ english }: { english: boolean }) {
  const label = (zh: string, en: string) => (english ? en : zh);
  const [title, setTitle] = useState(label("渡口", "The ferry landing"));
  const [body, setBody] = useState(
    label("雨停后，渡船回来了。", "The ferry returned after the rain."),
  );
  const [state, setState] = useState<"fixed" | "rough" | "open">("fixed");
  const [pinned, setPinned] = useState(true);
  const [cover, setCover] = useState(true);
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
              <FoldingDetails
                layout="outline"
                showCover={cover}
                details={
                  <>
                    <h2>{project.name}</h2>
                    <CoverSwitch visible={cover} onChange={setCover} />
                    <p className="look-card">
                      <CardStamp>{label("河", "R")}</CardStamp>
                      <strong>{label("渡船", "Ferry")}</strong>
                    </p>
                  </>
                }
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
              </FoldingDetails>
            </ProjectPage>
          </main>
        </AppFrame>
      </ProjectContext.Provider>
    </MemoryRouter>
  );
}

export function LookAccountExample({ empty }: { empty: boolean }) {
  const receipt = useSavedReceipt();
  return (
    <MemoryRouter>
      <AppFrame signOut={<button type="button">Sign out</button>}>
        <main id="main" tabIndex={-1}>
          {empty ? (
            <AccountPage>
              <EmptyState
                illustrated
                standalone
                title="Projects"
                description="Create a project or import a bundle to start writing."
                actions={
                  <PrimaryLink to="/projects/new">New project</PrimaryLink>
                }
                afterActions={
                  <details>
                    <summary>Recently deleted projects</summary>
                  </details>
                }
              />
            </AccountPage>
          ) : (
            <AccountPage title="Projects">
              <SelectionList
                label="Projects"
                layout="project"
                density="compact"
                rows={[
                  {
                    id: "one",
                    stamp: "R",
                    title: "River Notes",
                    description: "English",
                    time: <time dateTime="2026-01-01">1 January 2026</time>,
                    actions: (
                      <QuietAction onClick={receipt.saved}>Rename</QuietAction>
                    ),
                  },
                ]}
              />
              <SavedReceipt revision={receipt.revision} />
            </AccountPage>
          )}
        </main>
      </AppFrame>
    </MemoryRouter>
  );
}

export function LookShellExample({ crowded = false }: { crowded?: boolean }) {
  const { i18n } = useTranslation();
  const english = i18n.language === "en";
  const label = (zh: string, en: string) => (english ? en : zh);
  const receipt = useSavedReceipt();
  const [long, setLong] = useState(false);
  const project = {
    id: "example",
    name: "A very long name about the harbour at the furthest edge of the river "
      .repeat(3)
      .trim(),
    writing_language: "en",
    created_at: "2026-01-01T00:00:00Z",
    updated_at: "2026-01-01T00:00:00Z",
  };
  registerProjectHeaderAction({
    id: "review-capture",
    order: 1,
    Component: () => (
      <HeaderAction>
        {crowded
          ? label("+ 记点子", "+ Add idea")
          : label("记点子", "Add idea")}
      </HeaderAction>
    ),
  });
  if (crowded) {
    const entries = [
      ["outline", "", "脉络", "Outline"],
      ["scenes", "/scenes", "正文", "Writing"],
      ["cards", "/cards", "设定卡", "Story cards"],
      ["ideas", "/ideas", "点子", "Ideas"],
      ["help", "/help", "求助", "Get help"],
      ["adoptions", "/adoptions", "采纳记录", "Adoption records"],
      ["settings", "/settings", "项目设置", "Project settings"],
      ["transfer", "/transfer", "导入导出", "Import and export"],
      ["books", "/books", "成书", "Book"],
      ["screenplays", "/screenplays", "剧本", "Screenplay"],
    ] as const;
    entries.forEach(([id, suffix, zh, en], order) => {
      i18n.addResource(i18n.language, "fixture", id, label(zh, en));
      registerNavigation({
        id,
        area: "project",
        route: "/p/:project" + suffix,
        labelKey: "fixture:" + id,
        order,
      });
    });
    const accountEntries = [
      ["projects", "/projects", "projects:navigation"],
      ["keys", "/me/keys", "keys:title"],
      ["usage", "/me/usage", "usage:title"],
      ["account", "/me/account", "projects:account.title"],
    ] as const;
    accountEntries.forEach(([id, route, labelKey], order) => {
      registerNavigation({ id, route, labelKey, order, area: "account" });
    });
  }
  return (
    <MemoryRouter
      initialEntries={[crowded ? "/p/example/transfer" : "/p/example"]}
    >
      <ProjectContext.Provider value={project}>
        <AppFrame
          projectLabel={project.name}
          savedRevision={receipt.revision}
          accountHint={
            crowded
              ? () => label("还没有模型密钥", "No model keys yet")
              : undefined
          }
          signOut={
            <button type="button">
              {label(crowded ? "退出登录" : "退出", "Sign out")}
            </button>
          }
        >
          <main id="main">
            <h1>Unframed screen</h1>
            <p>First short paragraph.</p>
            <p>Second short paragraph.</p>
            <QuietAction disabled destructive>
              Delete draft
            </QuietAction>
            <button type="button" onClick={() => setLong(true)}>
              Show long content
            </button>
            {long &&
              Array.from({ length: 48 }, (_, index) => (
                <p key={index}>Example record {index + 1}</p>
              ))}
            {long && (
              <button type="button" onClick={receipt.saved}>
                Save at the bottom
              </button>
            )}
          </main>
        </AppFrame>
      </ProjectContext.Provider>
    </MemoryRouter>
  );
}
