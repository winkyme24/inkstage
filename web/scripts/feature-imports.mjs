import path from "node:path";
import { fileURLToPath } from "node:url";

const featureRoot = fileURLToPath(new URL("../src/features", import.meta.url));
const webRoot = fileURLToPath(new URL("../", import.meta.url));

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
      inward: "Shared and API modules cannot import a feature.",
      dynamic:
        "Use a literal module specifier so the feature boundary can be checked.",
    },
  },
  create(context) {
    const filename = context.filename;
    const feature = featureOf(filename);

    function resolve(specifier) {
      return specifier.startsWith("/")
        ? path.resolve(webRoot, "." + specifier)
        : path.resolve(path.dirname(filename), specifier);
    }

    function reportBoundary(source) {
      context.report({
        node: source,
        messageId: feature ? "boundary" : "inward",
      });
    }

    function check(source, glob = false) {
      if (!source) return;
      if (source.type !== "Literal" || typeof source.value !== "string") {
        context.report({ node: source, messageId: "dynamic" });
        return;
      }

      const specifier = source.value;
      if (glob && specifier.startsWith("!")) return;
      const target = resolve(
        glob
          ? specifier.split(/[\/\\][^\/\\]*[*?\[\]{}()]/u, 1)[0]
          : specifier.split(/[?#]/u, 1)[0],
      );
      const imported = featureOf(target);
      if (imported && imported !== feature) {
        reportBoundary(source);
      } else if (glob && !imported) {
        const [parent] = path.relative(target, featureRoot).split(path.sep);
        if (parent !== ".." && !path.isAbsolute(parent)) reportBoundary(source);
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
      'CallExpression[callee.object.type="MetaProperty"][callee.property.name="glob"]':
        (node) => {
          const patterns = node.arguments[0];
          if (patterns?.type === "ArrayExpression") {
            for (const pattern of patterns.elements) check(pattern, true);
          } else {
            check(patterns, true);
          }
        },
    };
  },
};
