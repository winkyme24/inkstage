import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import { BrowserRouter } from "react-router";
import { initializeI18n } from "./locales/i18n";
import { App } from "./shell/App";
import { captureSetupToken } from "./shell/setup-token";
import { registeredSignIn } from "./shell/sign-in";
import { registerExtensionRoutes } from "./register-features";
import "./styles/tokens.css";
import "./styles/base.css";

await registerExtensionRoutes();
const setupToken = registeredSignIn()
  ? undefined
  : captureSetupToken(window.location, window.history);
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
      <App language={i18n} setupToken={setupToken} />
    </BrowserRouter>
  </StrictMode>,
);
