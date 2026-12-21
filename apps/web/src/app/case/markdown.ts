// A pagina /case (F9-S2, US-092) mostra o docs/case-study.md que o
// `python -m case.build` gera e o Kleber revisa. O site nao tem biblioteca de
// Markdown, e o case usa um subconjunto pequeno: titulos, paragrafos, listas,
// tabelas, citacoes e, dentro do texto, `codigo`, **negrito**, _italico_ e
// [links](https://...). Logica pura aqui, para o node --test; nada vira HTML
// cru (sem dangerouslySetInnerHTML): a pagina desenha os blocos.

export type Inline =
  | { kind: "text"; text: string }
  | { kind: "code"; text: string }
  | { kind: "strong"; children: Inline[] }
  | { kind: "em"; children: Inline[] }
  | { kind: "link"; href: string; children: Inline[] };

export type Block =
  | { kind: "heading"; level: number; text: string }
  | { kind: "paragraph"; text: string }
  | { kind: "list"; items: string[] }
  | { kind: "quote"; lines: string[] }
  | { kind: "table"; header: string[]; rows: string[][] };

/** Os blocos do documento. Comentarios HTML (notas ao revisor) saem. */
export function parseBlocks(markdown: string): Block[] {
  const lines = markdown.replace(/<!--[\s\S]*?-->/g, "").split(/\r?\n/);
  const blocks: Block[] = [];
  let paragraph: string[] = [];
  const flush = () => {
    if (paragraph.length) blocks.push({ kind: "paragraph", text: paragraph.join(" ") });
    paragraph = [];
  };
  for (let i = 0; i < lines.length; i++) {
    const line = lines[i].trimEnd();
    const heading = /^(#{1,4})\s+(.*)$/.exec(line);
    if (!line.trim()) {
      flush();
    } else if (heading) {
      flush();
      blocks.push({ kind: "heading", level: heading[1].length, text: heading[2].trim() });
    } else if (line.trimStart().startsWith("|")) {
      flush();
      const rows: string[][] = [];
      while (i < lines.length && lines[i].trimStart().startsWith("|")) {
        rows.push(splitRow(lines[i]));
        i++;
      }
      i--;
      const [header = [], ...rest] = rows;
      const body = rest.filter((row) => !row.every((c) => /^:?-{3,}:?$/.test(c)));
      blocks.push({ kind: "table", header, rows: body });
    } else if (/^>\s?/.test(line)) {
      flush();
      const quote: string[] = [];
      while (i < lines.length && /^>\s?/.test(lines[i])) {
        quote.push(lines[i].replace(/^>\s?/, "").trim());
        i++;
      }
      i--;
      blocks.push({ kind: "quote", lines: quote });
    } else if (/^\s*-\s+/.test(line)) {
      flush();
      const items: string[] = [];
      while (i < lines.length && lines[i].trim()) {
        const item = /^\s*-\s+(.*)$/.exec(lines[i]);
        if (item) items.push(item[1].trim());
        else if (items.length) items[items.length - 1] += ` ${lines[i].trim()}`;
        i++;
      }
      i--;
      blocks.push({ kind: "list", items });
    } else {
      paragraph.push(line.trim());
    }
  }
  flush();
  return blocks;
}

/** "| a | b \| c |" -> ["a", "b | c"]. */
export function splitRow(line: string): string[] {
  const cells: string[] = [];
  let cell = "";
  const text = line.trim().replace(/^\|/, "").replace(/\|$/, "");
  for (let i = 0; i < text.length; i++) {
    if (text[i] === "\\" && text[i + 1] === "|") {
      cell += "|";
      i++;
    } else if (text[i] === "|") {
      cells.push(cell.trim());
      cell = "";
    } else {
      cell += text[i];
    }
  }
  cells.push(cell.trim());
  return cells;
}

/** So links para o repo/sites (https) ou paginas do proprio site. */
export function safeHref(href: string): string | null {
  return /^https:\/\//.test(href) || /^\/(?!\/)/.test(href) ? href : null;
}

/** Fim de um [texto](url) que comeca em `start`, ou -1. */
function linkEnd(s: string, start: number): { end: number; text: string; href: string } | null {
  let depth = 0;
  for (let i = start; i < s.length; i++) {
    if (s[i] === "`") {
      const close = s.indexOf("`", i + 1);
      if (close < 0) return null;
      i = close;
    } else if (s[i] === "[") depth++;
    else if (s[i] === "]") {
      depth--;
      if (depth === 0) {
        if (s[i + 1] !== "(") return null;
        const close = s.indexOf(")", i + 2);
        if (close < 0) return null;
        return { end: close + 1, text: s.slice(start + 1, i), href: s.slice(i + 2, close) };
      }
    }
  }
  return null;
}

const isWord = (ch: string | undefined) => ch !== undefined && /[\p{L}\p{N}]/u.test(ch);

/** Onde fecha o _italico_ (ou *italico*) aberto em `start`, pulando codigo e links. */
function emphasisEnd(s: string, start: number, marker: string): number {
  for (let i = start + 1; i < s.length; i++) {
    if (s[i] === "`") {
      const close = s.indexOf("`", i + 1);
      if (close < 0) return -1;
      i = close;
    } else if (s[i] === "[") {
      const link = linkEnd(s, i);
      if (link) i = link.end - 1;
    } else if (s[i] === marker && i > start + 1 && !isWord(s[i + 1]) && s[i - 1] !== " ") {
      return i;
    }
  }
  return -1;
}

export function parseInline(s: string): Inline[] {
  const out: Inline[] = [];
  let text = "";
  const push = (token: Inline) => {
    if (text) out.push({ kind: "text", text });
    text = "";
    out.push(token);
  };
  for (let i = 0; i < s.length; i++) {
    const ch = s[i];
    if (ch === "`") {
      const close = s.indexOf("`", i + 1);
      if (close > i) {
        push({ kind: "code", text: s.slice(i + 1, close) });
        i = close;
        continue;
      }
    } else if (ch === "[") {
      const link = linkEnd(s, i);
      const href = link ? safeHref(link.href) : null;
      if (link && href) {
        push({ kind: "link", href, children: parseInline(link.text) });
        i = link.end - 1;
        continue;
      }
    } else if (ch === "*" && s[i + 1] === "*") {
      const close = s.indexOf("**", i + 2);
      if (close > i + 2) {
        push({ kind: "strong", children: parseInline(s.slice(i + 2, close)) });
        i = close + 1;
        continue;
      }
    } else if ((ch === "_" || ch === "*") && !isWord(s[i - 1]) && s[i + 1] && s[i + 1] !== " ") {
      const close = emphasisEnd(s, i, ch);
      if (close > 0) {
        push({ kind: "em", children: parseInline(s.slice(i + 1, close)) });
        i = close;
        continue;
      }
    }
    text += ch;
  }
  if (text) out.push({ kind: "text", text });
  return out;
}

/** O titulo do documento (o primeiro "# ") e o resto. */
export function splitTitle(blocks: Block[]): { title: string | null; body: Block[] } {
  const index = blocks.findIndex((b) => b.kind === "heading" && b.level === 1);
  if (index < 0) return { title: null, body: blocks };
  const heading = blocks[index] as { kind: "heading"; text: string };
  return { title: heading.text, body: blocks.filter((_, i) => i !== index) };
}

/** "8. Limitations" -> "limitations": a ancora de cada secao. */
export function anchor(text: string): string {
  return text
    .toLowerCase()
    .replace(/^\d+\.\s*/, "")
    .replace(/[^\p{L}\p{N}]+/gu, "-")
    .replace(/^-|-$/g, "");
}
