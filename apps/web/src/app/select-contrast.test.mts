// Lista aberta dos <select> legivel nos dois temas (teste do piloto, 21/12:
// no tema escuro, as opcoes saiam com fundo branco e texto cinza-claro).
//
// A correcao e global, em globals.css: color-scheme light/dark e cor explicita
// de option/optgroup. Este teste falha se (a) a regra global sumir, (b) as
// cores do tema perderem o contraste de 4.5:1, ou (c) algum <select>/<option>
// do site trouxer estilo proprio que possa desfazer a regra.
import assert from "node:assert/strict";
import { readdirSync, readFileSync, statSync } from "node:fs";
import { join, relative } from "node:path";
import { test } from "node:test";
import { fileURLToPath } from "node:url";

const APP = fileURLToPath(new URL(".", import.meta.url));
// Sem comentarios: o texto deles nao conta como regra.
const CSS = readFileSync(join(APP, "globals.css"), "utf8").replace(/\/\*[\s\S]*?\*\//g, "");

function tsxFiles(dir: string): string[] {
  return readdirSync(dir).flatMap((name) => {
    const path = join(dir, name);
    if (statSync(path).isDirectory()) return tsxFiles(path);
    return name.endsWith(".tsx") ? [path] : [];
  });
}

const FILES = tsxFiles(APP).map((path) => ({
  name: relative(APP, path).replace(/\\/g, "/"),
  text: readFileSync(path, "utf8"),
}));

/** Bloco :root { ... } de nivel superior ou dentro do media query escuro. */
function rootVars(css: string): Record<string, string> {
  const vars: Record<string, string> = {};
  for (const m of css.matchAll(/--(background|foreground):\s*(#[0-9a-fA-F]{6})/g)) vars[m[1]] = m[2];
  return vars;
}

// Os blocos "@media (prefers-color-scheme: dark) { :root { ... } }" sao o tema
// escuro; o resto do arquivo e o claro.
const DARK_BLOCK = /@media \(prefers-color-scheme: dark\)\s*\{([\s\S]*?\}\s*)\}/g;
const darkCss = [...CSS.matchAll(DARK_BLOCK)].map((m) => m[1]).join("\n");
const lightCss = CSS.replace(DARK_BLOCK, "");

function luminance(hex: string): number {
  const [r, g, b] = [1, 3, 5].map((i) => {
    const c = parseInt(hex.slice(i, i + 2), 16) / 255;
    return c <= 0.03928 ? c / 12.92 : ((c + 0.055) / 1.055) ** 2.4;
  });
  return 0.2126 * r + 0.7152 * g + 0.0722 * b;
}

function contrast(a: string, b: string): number {
  const [hi, lo] = [luminance(a), luminance(b)].sort((x, y) => y - x);
  return (hi + 0.05) / (lo + 0.05);
}

test("the site sets color-scheme for both themes, so native controls follow the theme", () => {
  assert.match(lightCss, /:root\s*\{[^}]*color-scheme:\s*light/);
  assert.match(darkCss, /:root\s*\{[^}]*color-scheme:\s*dark/);
});

test("options get explicit theme colors, outside any @layer", () => {
  const rule = /select option,\s*select optgroup\s*\{([^}]*)\}/.exec(CSS);
  assert.ok(rule, "missing the select option rule in globals.css");
  assert.match(rule[1], /background-color:\s*var\(--background\)/);
  assert.match(rule[1], /color:\s*var\(--foreground\)/);
  const before = CSS.slice(0, rule.index);
  assert.equal((before.match(/@layer/g) ?? []).length, 0, "keep the rule unlayered so utilities cannot undo it");
});

test("option text has at least 4.5:1 contrast in light and dark", () => {
  for (const [theme, css] of [
    ["light", lightCss],
    ["dark", darkCss],
  ] as const) {
    const v = rootVars(css);
    assert.ok(v.background && v.foreground, `${theme}: theme colors not found`);
    const ratio = contrast(v.background, v.foreground);
    assert.ok(ratio >= 4.5, `${theme}: contrast ${ratio.toFixed(2)} < 4.5`);
  }
});

test("the checker finds the selects of the site", () => {
  const withSelect = FILES.filter((f) => f.text.includes("<select"));
  assert.ok(withSelect.some((f) => f.name === "pilot/pilot-panel.tsx"));
  assert.ok(withSelect.length >= 8, `only ${withSelect.length} files with <select>`);
});

test("no <select> or <option> carries its own inline style, and no <option> its own classes", () => {
  const offenders: string[] = [];
  for (const { name, text } of FILES) {
    // A tag de abertura inteira, mesmo quebrada em varias linhas.
    for (const m of text.matchAll(/<(select|option)\b[^>]*>/g)) {
      const tag = m[0];
      const line = text.slice(0, m.index).split("\n").length;
      if (/\bstyle=/.test(tag)) offenders.push(`${name}:${line} <${m[1]} style>`);
      if (m[1] === "option" && /\bclassName=/.test(tag)) offenders.push(`${name}:${line} <option className>`);
    }
  }
  assert.deepEqual(offenders, [], "style the options only in globals.css");
});
