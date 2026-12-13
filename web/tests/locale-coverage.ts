import ts from "typescript";

function record(value: unknown): Record<string, unknown> {
  return value && typeof value === "object" && !Array.isArray(value)
    ? (value as Record<string, unknown>)
    : {};
}

function messageKeys(messages: unknown, prefix: string): string[] {
  if (typeof messages === "string" && messages.trim()) return [prefix];
  const entries = Object.entries(record(messages));
  if (!entries.length) {
    throw new Error(`Expected a translation or nested messages at ${prefix}`);
  }
  return entries.flatMap(([key, value]) =>
    messageKeys(value, `${prefix}${prefix.endsWith(":") ? "" : "."}${key}`),
  );
}

function schemaCodeKeys(value: unknown, group: string): string[] {
  const schema = record(value);
  const literals = Array.isArray(schema.enum) ? schema.enum : [schema.const];
  const keys = literals
    .filter((literal): literal is string => typeof literal === "string")
    .map((code) => `common:codes.${group}.${code}`);
  const properties = Object.entries(record(schema.properties)).flatMap(
    ([name, property]) => schemaCodeKeys(property, `${group}.${name}`),
  );
  const children = [
    "anyOf",
    "allOf",
    "oneOf",
    "items",
    "additionalProperties",
  ].flatMap((field) => {
    const nested = schema[field];
    return (Array.isArray(nested) ? nested : [nested])
      .filter((part) => part && typeof part === "object")
      .flatMap((part) => schemaCodeKeys(part, group));
  });
  return [...keys, ...properties, ...children];
}

function operationCodeKeys(value: unknown, group: string): string[] {
  if (Array.isArray(value)) {
    return value.flatMap((part) => {
      const name = record(part).name;
      return operationCodeKeys(
        part,
        typeof name === "string" ? `${group}.${name}` : group,
      );
    });
  }
  return Object.entries(record(value)).flatMap(([field, child]) =>
    field === "schema"
      ? schemaCodeKeys(child, group)
      : operationCodeKeys(child, `${group}.${field}`),
  );
}

export function apiCodeKeys(document: unknown): string[] {
  const openapi = record(document);
  const components = Object.entries(
    record(record(openapi.components).schemas),
  ).flatMap(([name, schema]) => schemaCodeKeys(schema, name));
  const inline = Object.values(record(openapi.paths)).flatMap((path) =>
    Object.values(record(path)).flatMap((value) => {
      const operation = record(value);
      return typeof operation.operationId === "string"
        ? operationCodeKeys(operation, `operations.${operation.operationId}`)
        : [];
    }),
  );
  return sortedKeys([...components, ...inline]);
}

export function sourceKeys(
  source: Record<string, string>,
  apiKeys: string[] = [],
): string[] {
  const keys: string[] = [];

  for (const [filename, contents] of Object.entries(source)) {
    const file = ts.createSourceFile(
      filename,
      contents,
      ts.ScriptTarget.Latest,
    );
    function visit(node: ts.Node) {
      if (ts.isCallExpression(node)) {
        const callee = node.expression;
        const name = ts.isPropertyAccessExpression(callee)
          ? callee.name
          : callee;
        if (ts.isIdentifier(name) && name.text === "t") {
          const key = node.arguments[0];
          if (
            key &&
            ts.isStringLiteralLike(key) &&
            /^[\w-]+:[^:\s]+$/u.test(key.text)
          ) {
            keys.push(key.text);
          } else {
            // Only API groups whose complete set of labels is tested may use computed keys.
            const prefix =
              key && ts.isTemplateExpression(key) ? key.head.text : "";
            const span =
              key && ts.isTemplateExpression(key)
                ? key.templateSpans[0]
                : undefined;
            const matching = apiKeys.filter((apiKey) =>
              apiKey.startsWith(prefix),
            );
            if (
              prefix.startsWith("common:codes.") &&
              prefix.endsWith(".") &&
              span &&
              ts.isTemplateTail(span.literal) &&
              !span.literal.text &&
              matching.length > 0 &&
              prefix !== "common:codes."
            ) {
              keys.push(...matching);
            } else {
              const { line } = file.getLineAndCharacterOfPosition(
                node.getStart(file),
              );
              throw new Error(
                `${filename}:${line + 1}: t() needs a literal, namespace-qualified key or a known API code group`,
              );
            }
          }
        }
      }
      ts.forEachChild(node, visit);
    }
    visit(file);
  }
  return sortedKeys(keys);
}

export function localeKeys(
  namespaces: Record<string, unknown>,
  locale: string,
  expected: string[],
): string[] {
  const labels = Object.entries(namespaces).flatMap(([namespace, messages]) =>
    messageKeys(messages, `${namespace}:`),
  );
  const expectedKeys = new Set(expected);
  const categories = new Intl.PluralRules(locale).resolvedOptions()
    .pluralCategories;
  const plurals = new Map<string, Set<string>>();
  const keys = labels.map((key) => {
    if (expectedKeys.has(key)) return key;
    const suffix = /_(zero|one|two|few|many|other)$/u.exec(key)?.[1];
    if (!suffix) return key;
    const base = key.slice(0, -suffix.length - 1);
    if (!expectedKeys.has(base)) return key;
    const forms = plurals.get(base) ?? new Set<string>();
    forms.add(suffix);
    plurals.set(base, forms);
    return base;
  });

  for (const [base, forms] of plurals) {
    if (
      !categories.every((category) => forms.has(category)) ||
      [...forms].some(
        (form) =>
          form !== "zero" && !categories.some((category) => category === form),
      )
    ) {
      throw new Error(
        `${locale}: wrong plural forms for ${base}; expected ${categories.join(", ")}`,
      );
    }
  }
  return sortedKeys(keys);
}

export function sortedKeys(keys: string[]): string[] {
  return [...new Set(keys)].sort();
}
