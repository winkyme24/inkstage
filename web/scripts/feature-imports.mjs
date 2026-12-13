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

function entryOf(filename) {
  const parts = path.relative(featureRoot, filename).split(path.sep);
  return parts.length === 2 ? parts[1].replace(/\.ts$/u, "") : undefined;
}

function isInvalidation(reference) {
  let key = reference;
  while (
    (key.parent.type === "MemberExpression" && key.parent.object === key) ||
    (key.parent.type === "CallExpression" && key.parent.callee === key)
  ) {
    key = key.parent;
  }
  const property = key.parent;
  if (
    property.type !== "Property" ||
    property.value !== key ||
    property.computed ||
    property.key.name !== "queryKey" ||
    property.parent.type !== "ObjectExpression"
  )
    return false;
  const filters = property.parent;
  const call = filters.parent;
  return (
    call.type === "CallExpression" &&
    call.arguments[0] === filters &&
    call.callee.type === "MemberExpression" &&
    !call.callee.computed &&
    call.callee.property.name === "invalidateQueries"
  );
}

export default {
  meta: {
    messages: {
      boundary:
        "Use another feature's public.ts or invalidate queries with its keys.ts.",
      inward: "Shared and API modules cannot import a feature.",
      dynamic:
        "Use a literal module specifier so the feature boundary can be checked.",
      invalidate: "Use cross-feature query keys only in invalidateQueries.",
      publicStar: "Name each export in a feature's public.ts.",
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
        const entry = entryOf(target);
        if (feature && !glob && specifier === specifier.split(/[?#]/u, 1)[0]) {
          if (
            entry === "public" &&
            ["ImportDeclaration", "ImportExpression", "TSImportType"].includes(
              source.parent.type,
            )
          )
            return;
          if (entry === "keys" && source.parent.type === "ImportDeclaration") {
            const variables = context.sourceCode.getDeclaredVariables(
              source.parent,
            );
            if (variables.length) {
              for (const variable of variables) {
                for (const reference of variable.references) {
                  if (!isInvalidation(reference.identifier))
                    context.report({
                      node: reference.identifier,
                      messageId: "invalidate",
                    });
                }
              }
              return;
            }
          }
        }
        reportBoundary(source);
      } else if (glob && !imported) {
        const [parent] = path.relative(target, featureRoot).split(path.sep);
        if (parent !== ".." && !path.isAbsolute(parent)) reportBoundary(source);
      }
    }

    return {
      ImportDeclaration: (node) => check(node.source),
      ExportNamedDeclaration: (node) => check(node.source),
      ExportAllDeclaration(node) {
        if (feature && entryOf(filename) === "public") {
          context.report({ node, messageId: "publicStar" });
        } else {
          check(node.source);
        }
      },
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
