import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import { useTranslation } from "react-i18next";
import { initializeI18n } from "./locales/i18n";
import "./styles/tokens.css";

function Placeholder() {
  const { t } = useTranslation();
  return (
    <main>
      <h1>{t("common:title")}</h1>
    </main>
  );
}

const i18n = await initializeI18n(navigator.language);

function updateDocumentLanguage(language: string) {
  document.documentElement.lang = language;
  document.title = i18n.t("common:title");
}

i18n.on("languageChanged", updateDocumentLanguage);
updateDocumentLanguage(i18n.language);

createRoot(document.getElementById("root")!).render(
  <StrictMode>
    <Placeholder />
  </StrictMode>,
);
