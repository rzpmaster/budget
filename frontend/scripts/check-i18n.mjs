import fs from "node:fs";
import path from "node:path";
import {fileURLToPath} from "node:url";
import {parse} from "@formatjs/icu-messageformat-parser";
import ts from "typescript";

const root = process.argv[2] ? path.resolve(process.argv[2]) : path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");
const messagesDir = path.join(root, "messages");
const baseline = JSON.parse(fs.readFileSync(path.join(messagesDir, "zh-CN.json"), "utf8"));
const failures = [];
function flatten(object, prefix = "") {
  return Object.fromEntries(Object.entries(object).flatMap(([key, value]) => {
    const full = prefix ? `${prefix}.${key}` : key;
    return typeof value === "string" ? [[full, value]] : Object.entries(flatten(value, full));
  }));
}
function argumentsOf(message) {
  const names = new Set();
  function walk(nodes) {
    for (const node of nodes) {
      if ([1, 2, 3, 4, 5, 6].includes(node.type)) names.add(node.value);
      if (node.options) for (const option of Object.values(node.options)) walk(option.value);
      if (node.children) walk(node.children);
    }
  }
  walk(parse(message));
  return [...names].sort().join(",");
}
const reference = flatten(baseline);
for (const file of fs.readdirSync(messagesDir).filter(file => file.endsWith(".json"))) {
  const entries = flatten(JSON.parse(fs.readFileSync(path.join(messagesDir, file), "utf8")));
  for (const key of new Set([...Object.keys(reference), ...Object.keys(entries)])) {
    if (!(key in reference)) failures.push(`${file}: extra key ${key}`);
    else if (!entries[key]?.trim()) failures.push(`${file}: missing or empty key ${key}`);
    else {
      try {
        if (argumentsOf(reference[key]) !== argumentsOf(entries[key])) failures.push(`${file}: ICU arguments differ for ${key}`);
      } catch (error) { failures.push(`${file}: invalid ICU syntax in ${key}: ${error.message}`); }
    }
  }
}
// Detect Chinese UI copy added directly to components instead of the catalogs.
function scan(directory) {
  for (const entry of fs.readdirSync(directory, {withFileTypes: true})) {
    const full = path.join(directory, entry.name);
    if (entry.isDirectory()) scan(full);
    else if (entry.name.endsWith(".tsx") && entry.name !== "layout.tsx") {
      const code = fs.readFileSync(full, "utf8");
      const source = ts.createSourceFile(full, code, ts.ScriptTarget.Latest, true, ts.ScriptKind.TSX);
      function walk(node) {
        if ((ts.isJsxText(node) || ts.isStringLiteral(node) || ts.isNoSubstitutionTemplateLiteral(node) || ts.isTemplateHead(node) || ts.isTemplateMiddle(node) || ts.isTemplateTail(node)) && /[\u3400-\u9fff]/u.test(node.text)) {
          const line = source.getLineAndCharacterOfPosition(node.getStart(source)).line + 1;
          failures.push(`${path.relative(root, full)}:${line}: move UI copy into messages/*.json`);
        }
        ts.forEachChild(node, walk);
      }
      walk(source);
    }
  }
}
scan(path.join(root, "src"));
if (failures.length) {
  console.error(failures.join("\n"));
  process.exitCode = 1;
} else console.log(`i18n: ${Object.keys(reference).length} keys checked; locale keys, ICU arguments and UI copy are consistent.`);
