const fs = require("node:fs");
const path = require("node:path");

const DIRECTIVE_PREFIXES = [
  "<reference",
  "@vitest-environment",
  "eslint-disable",
  "eslint-enable",
  "@ts-nocheck",
  "@ts-ignore",
  "@ts-expect-error",
];

function isDirective(body) {
  const inner = body
    .replace(/^\/\*+/, "")
    .replace(/^\/\/+/, "")
    .replace(/^\*+/, "")
    .trim();
  return DIRECTIVE_PREFIXES.some((prefix) => inner.startsWith(prefix));
}

const ROOT = path.resolve(__dirname, "..");
const TYPESCRIPT = path.join(ROOT, "web", "node_modules", "typescript");

function loadTypeScript() {
  if (!fs.existsSync(path.join(TYPESCRIPT, "package.json"))) return null;
  return require(TYPESCRIPT);
}

function exportedCommentPositions(ts, text, sourceFile) {
  const exempt = new Set();
  for (const statement of sourceFile.statements) {
    const modifiers = ts.canHaveModifiers(statement) ? ts.getModifiers(statement) : undefined;
    if (!modifiers) continue;
    if (!modifiers.some((modifier) => modifier.kind === ts.SyntaxKind.ExportKeyword)) continue;
    for (const range of ts.getLeadingCommentRanges(text, statement.getFullStart()) || []) {
      if (!text.slice(range.pos, range.pos + 3).startsWith("/**")) continue;
      if (text.slice(range.pos, range.pos + 4) === "/**/") continue;
      for (let pos = range.pos; pos < range.end; pos += 1) exempt.add(pos);
    }
  }
  return exempt;
}

function jsxTextSpans(ts, sourceFile) {
  const spans = [];
  const visit = (node) => {
    if (node.kind === ts.SyntaxKind.JsxText) {
      spans.push([node.getStart(sourceFile), node.getEnd()]);
    }
    ts.forEachChild(node, visit);
  };
  visit(sourceFile);
  return spans;
}

function scanFile(ts, file) {
  const text = fs.readFileSync(file, "utf8");
  const jsx = file.endsWith(".tsx");
  const kind = jsx ? ts.ScriptKind.TSX : ts.ScriptKind.TS;
  const sourceFile = ts.createSourceFile(file, text, ts.ScriptTarget.Latest, true, kind);
  const exempt = exportedCommentPositions(ts, text, sourceFile);
  const textSpans = jsxTextSpans(ts, sourceFile);
  const scanner = ts.createScanner(
    ts.ScriptTarget.Latest,
    false,
    jsx ? ts.LanguageVariant.JSX : ts.LanguageVariant.Standard,
    text,
  );
  const hits = [];
  let templateDepth = 0;
  for (let token = scanner.scan(); token !== ts.SyntaxKind.EndOfFileToken; token = scanner.scan()) {
    if (token === ts.SyntaxKind.TemplateHead) {
      templateDepth += 1;
      continue;
    }
    if (token === ts.SyntaxKind.CloseBraceToken && templateDepth > 0) {
      const rescanned = scanner.reScanTemplateToken(false);
      if (rescanned === ts.SyntaxKind.TemplateTail) templateDepth -= 1;
      if (rescanned === ts.SyntaxKind.TemplateMiddle || rescanned === ts.SyntaxKind.TemplateTail) {
        continue;
      }
    }
    if (
      token !== ts.SyntaxKind.SingleLineCommentTrivia &&
      token !== ts.SyntaxKind.MultiLineCommentTrivia
    ) {
      continue;
    }
    const start = scanner.getTokenPos();
    if (exempt.has(start)) continue;
    if (textSpans.some(([from, to]) => start >= from && start < to)) continue;
    const body = text.slice(start, scanner.getTextPos());
    if (isDirective(body)) continue;
    const line = text.slice(0, start).split("\n").length;
    hits.push([line, body.slice(0, 60).replace(/\s+/g, " ")]);
  }
  return hits;
}

const ts = loadTypeScript();
if (!ts) {
  process.stdout.write(JSON.stringify({ unavailable: true }));
  process.exit(0);
}
const manifest = process.argv[2];
const files = manifest
  ? fs.readFileSync(manifest, "utf8").split("\n").filter(Boolean)
  : process.argv.slice(3);
const result = {};
for (const file of files) {
  const hits = scanFile(ts, path.resolve(file));
  if (hits.length) result[file] = hits;
}
process.stdout.write(JSON.stringify(result));
