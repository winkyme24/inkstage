import path from "node:path";
import { fileURLToPath } from "node:url";

const featureRoot = fileURLToPath(new URL("../src/features", import.meta.url));

function featureOf(filename) {
  const parts = path.relative(featureRoot, filename).split(path.sep);
  const [feature] = parts;
  if (!feature || feature === ".." || path.isAbsolute(feature)) {
    return undefined;
  }
  return feature === "assist" ? "outline" : feature;
}

export default {
  meta: {
    messages: {
      boundary:
        "Import through api, shell or shared instead of another feature.",
      dynamic:
        "Use a literal module specifier so the feature boundary can be checked.",
    },
  },
  create(context) {
    const filename = context.filename;
    const feature = featureOf(filename);

    function check(source) {
      if (!source || !feature) return;
      if (source.type !== "Literal" || typeof source.value !== "string") {
        context.report({ node: source, messageId: "dynamic" });
        return;
      }

      const specifier = source.value.split(/[?#]/u, 1)[0];
      const target = specifier.startsWith("/")
        ? path.resolve(context.cwd, "." + specifier)
        : path.resolve(path.dirname(filename), specifier);
      const imported = featureOf(target);
      if (imported && imported !== feature) {
        context.report({ node: source, messageId: "boundary" });
      }
    }

    return {
      ImportDeclaration: (node) => check(node.source),
      ExportNamedDeclaration: (node) => check(node.source),
      ExportAllDeclaration: (node) => check(node.source),
      ImportExpression: (node) => check(node.source),
      TSImportType: (node) => check(node.source),
      TSExternalModuleReference: (node) => check(node.expression),
      'CallExpression[callee.name="require"]': (node) =>
        check(node.arguments[0]),
    };
  },
};
