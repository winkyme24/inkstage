import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import { BrowserRouter } from "react-router";
import { initializeI18n } from "./locales/i18n";
import { App } from "./shell/App";
import "./styles/tokens.css";
import "./styles/base.css";

// Feature modules register their routes and navigation when the app starts.
import.meta.glob("./features/**/*.route.tsx", { eager: true });

const i18n = await initializeI18n(navigator.language);

function updateDocumentLanguage(language: string) {
  document.documentElement.lang = language;
  document.title = i18n.t("common:title");
}

i18n.on("languageChanged", updateDocumentLanguage);
updateDocumentLanguage(i18n.language);

createRoot(document.getElementById("root")!, { onCaughtError() {} }).render(
  <StrictMode>
    <BrowserRouter>
      <App language={i18n} />
    </BrowserRouter>
  </StrictMode>,
);
