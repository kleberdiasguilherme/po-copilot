// Nenhuma pagina pode passar da largura de um celular de 375 px (revisao de
// 20/12: /user-story tinha 399 px e /feedback 383 px).
//
// O repo nao tem navegador nos testes (nem Playwright), entao esta checagem e
// estatica: le o JSX de todas as paginas do menu e falha nos padroes que ja
// estouraram a largura aqui (as regras pegam os casos de 20/12). A
// conferencia de verdade (document.documentElement.scrollWidth a 375 px, no
// navegador) continua no teste manual do Kleber.
import assert from "node:assert/strict";
import { readdirSync, readFileSync, statSync } from "node:fs";
import { join, relative } from "node:path";
import { test } from "node:test";
import { fileURLToPath } from "node:url";

const APP = fileURLToPath(new URL(".", import.meta.url));
// 375 px menos o padding lateral das paginas (px-6 = 24 px de cada lado).
const CONTENT_WIDTH_PX = 375 - 48;

function tsxFiles(dir: string): string[] {
  return readdirSync(dir).flatMap((name) => {
    const path = join(dir, name);
    if (statSync(path).isDirectory()) return tsxFiles(path);
    return name.endsWith(".tsx") ? [path] : [];
  });
}

const FILES = tsxFiles(APP).map((path) => ({
  name: relative(APP, path).replace(/\\/g, "/"),
  lines: readFileSync(path, "utf8").split(/\r?\n/),
}));

function classTokens(line: string): string[][] {
  // className="..." e className={`...`}: o texto das classes de cada um.
  const found: string[][] = [];
  for (const match of line.matchAll(/className=(?:"([^"]*)"|\{`([^`]*)`\})/g)) {
    found.push((match[1] ?? match[2]).split(/\s+/).filter(Boolean));
  }
  return found;
}

const isRow = (classes: string[]) =>
  (classes.includes("flex") || classes.includes("inline-flex")) &&
  !classes.includes("flex-col") &&
  !classes.includes("flex-wrap");

test("the checker reads the app pages", () => {
  for (const page of ["page.tsx", "user-story/generator.tsx", "feedback/feedback-workspace.tsx"]) {
    assert.ok(FILES.some((f) => f.name === page), page);
  }
});

test("a row that refuses to shrink (flex + shrink-0) wraps its items", () => {
  const offenders: string[] = [];
  for (const { name, lines } of FILES) {
    lines.forEach((line, i) => {
      for (const classes of classTokens(line)) {
        if (isRow(classes) && classes.includes("shrink-0")) offenders.push(`${name}:${i + 1}`);
      }
    });
  }
  assert.deepEqual(offenders, [], "add flex-wrap: on a 375 px screen the buttons must go to the next line");
});

test("a row built from a list (.map) wraps, so more items never widen the page", () => {
  const offenders: string[] = [];
  for (const { name, lines } of FILES) {
    lines.forEach((line, i) => {
      for (const classes of classTokens(line)) {
        if (!isRow(classes) || !classes.some((c) => c.startsWith("gap"))) continue;
        // A barra da navegacao rola de proposito, dentro dela mesma.
        if (classes.includes("overflow-x-auto")) continue;
        // O elemento abre nesta linha e mapeia uma lista logo dentro dele.
        const inside = lines.slice(i + 1, i + 3).join("\n");
        if (/^\s*\{[\w.?]+\.map\(/m.test(inside)) offenders.push(`${name}:${i + 1}`);
      }
    });
  }
  assert.deepEqual(offenders, [], "add flex-wrap to the row");
});

function widthPx(token: string): number | null {
  const m = /^(?:min-)?w-\[(\d+(?:\.\d+)?)(px|rem)\]$/.exec(token);
  if (!m) return null;
  return Number(m[1]) * (m[2] === "rem" ? 16 : 1);
}

test("anything wider than the phone sits inside a horizontal scroll box", () => {
  const offenders: string[] = [];
  for (const { name, lines } of FILES) {
    lines.forEach((line, i) => {
      for (const classes of classTokens(line)) {
        const wide = classes.map(widthPx).some((px) => px !== null && px > CONTENT_WIDTH_PX);
        if (!wide) continue;
        const before = lines.slice(Math.max(0, i - 3), i + 1).join("\n");
        if (!before.includes("overflow-x-auto")) offenders.push(`${name}:${i + 1}`);
      }
    });
  }
  assert.deepEqual(offenders, [], "wrap it in overflow-x-auto");
});

test("no long unbreakable text (a path, a file name) without break-all", () => {
  const offenders: string[] = [];
  for (const { name, lines } of FILES) {
    lines.forEach((line, i) => {
      const text = line.trim();
      // So texto solto do JSX: nada de atributo, codigo ou comentario.
      if (!text || /^(\/\/|\/?\*|import |export |const |let |return |if |case )/.test(text)) return;
      if (/[=;"'`]/.test(text.replace(/<code className="break-all">[^<]*<\/code>/g, ""))) return;
      const plain = text.replace(/<code className="break-all">[^<]*<\/code>/g, "");
      // Uma palavra so (letras, numeros, / . _ -) de 36+ caracteres: ~300 px.
      if (/[\w./-]{36,}/.test(plain)) offenders.push(`${name}:${i + 1}`);
    });
  }
  assert.deepEqual(offenders, [], "wrap the long word in <code className=\"break-all\">");
});
