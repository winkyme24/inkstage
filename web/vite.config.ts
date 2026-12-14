import { fileURLToPath } from "node:url";
import { defineConfig } from "vite";
import en from "./src/locales/en/upgrade.json";
import zhCN from "./src/locales/zh-CN/upgrade.json";

function escapeText(text: string) {
  return text.replaceAll("&", "&amp;").replaceAll("<", "&lt;");
}

export default defineConfig(({ mode }) => ({
  resolve: {
    alias: {
      // Point public builds at a file so neither glob matches any overlay.
      "@inkstage-overlays": fileURLToPath(
        new URL(
          mode === "extensions"
            ? "./src/extensions"
            : "./src/extensions/README.md",
          import.meta.url,
        ),
      ),
    },
  },
  build: { assetsInlineLimit: 0 },
  plugins: [
    {
      name: "inkstage-upgrade-notice",
      transformIndexHtml() {
        return Object.entries({ en, "zh-CN": zhCN }).map(
          ([lang, messages]) => ({
            tag: "aside",
            attrs: { hidden: true, lang, "data-asset-recovery": true },
            children: [
              {
                tag: "p",
                attrs: { role: "status" },
                children: escapeText(messages.notice),
              },
              {
                tag: "button",
                attrs: { type: "button", "data-asset-reload": true },
                children: escapeText(messages.reload),
              },
              {
                tag: "p",
                attrs: {
                  hidden: true,
                  role: "status",
                  "data-asset-reload-blocked": true,
                },
                children: escapeText(messages.reloadBlocked),
              },
            ],
            injectTo: "body-prepend" as const,
          }),
        );
      },
    },
  ],
}));
