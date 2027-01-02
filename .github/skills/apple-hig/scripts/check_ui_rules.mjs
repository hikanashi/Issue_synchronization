#!/usr/bin/env node
// Checks the mechanical rules of the apple-hig skill. Needs no packages.
import { readdirSync, readFileSync } from "node:fs";
import { dirname, join, relative, resolve } from "node:path";
import { fileURLToPath } from "node:url";

const root = resolve(dirname(fileURLToPath(import.meta.url)), "../../../..");
const frontend = resolve(process.argv[2] ?? join(root, "frontend"));
const problems = [];

const PALETTE =
  "slate|gray|zinc|neutral|stone|red|orange|amber|yellow|lime|green|emerald|teal|cyan|sky|blue|indigo|violet|purple|fuchsia|pink|rose";
const COLOR_UTILITY =
  "(?:bg|text|border(?:-[trblxyse])?|divide|outline|ring(?:-offset)?|shadow|fill|stroke|from|via|to|accent|caret|decoration|placeholder)";
const HEX = "#(?:[\\da-f]{8}|[\\da-f]{6}|[\\da-f]{3,4})\\b";
const COLOR_FUNCTION = "(?:rgb|hsl|hwb|lab|lch|oklab|oklch)a?\\((?!var\\()";
const NAMED_COLOR =
  "white|black|silver|gray|grey|red|maroon|yellow|olive|lime|green|aqua|cyan|teal|blue|navy|fuchsia|magenta|purple|orange|pink|brown";
const FIXED_COLOR = "固定色です。用途の名前が付いたトークンを使ってください";
const SOURCE_RULES = [
  [
    new RegExp(`\\b${COLOR_UTILITY}-(?:(?:${PALETTE})-\\d{2,3}|white|black)\\b`, "g"),
    FIXED_COLOR,
  ],
  [new RegExp(`\\b${COLOR_UTILITY}-\\[(?:color:)?(?:${HEX}|${COLOR_FUNCTION}|[a-z]+\\])`, "gi"), FIXED_COLOR],
  [new RegExp(`(?<!href=)(?:["'\`]|[:,\\s])(?:${HEX}|${COLOR_FUNCTION})`, "gi"), FIXED_COLOR],
  [new RegExp(`\\b(?:color|background|border|outline|fill|stroke)[\\w-]*:\\s*["'\`]?(?:[\\w.]+ )*(?:${NAMED_COLOR})\\b`, "gi"), FIXED_COLOR],
  [
    /\btext-(?:xs|sm|base|lg|[2-9]?xl|\[(?:length:)?\d[^\]]*\])(?![\w-])|\bfont-?size:/gi,
    "規定外の文字サイズです。text-body などを使ってください",
  ],
  [
    /[\p{Extended_Pictographic}✓✕⊘↻←→＋]/gu,
    "絵文字や記号のアイコンです。Icon コンポーネントを使ってください",
  ],
];

for (const entry of readdirSync(join(frontend, "src"), { recursive: true })) {
  if (!/\.(?:tsx?|css)$/.test(entry)) continue;
  const file = join(frontend, "src", entry);
  const source = readFileSync(file, "utf8")
    .replace(/\/\*[\s\S]*?\*\//g, (comment) => comment.replace(/[^\n]/g, ""))
    .replace(/(^|\s)\/\/.*$/gm, "$1");
  source.split("\n").forEach((line, index) => {
    for (const [pattern, message] of SOURCE_RULES) {
      for (const [found] of line.matchAll(pattern)) {
        problems.push(`${relative(root, file)}:${index + 1} "${found}" ${message}`);
      }
    }
  });
}

const css = readFileSync(join(frontend, "src/app/globals.css"), "utf8");
const readTokens = (query) => {
  const start = query ? css.indexOf(`@media ${query}`) : css.indexOf(":root");
  if (start < 0) throw new Error(`globals.css に ${query ?? ":root"} がありません`);
  const block = css.slice(css.indexOf(":root", start), css.indexOf("}", start));
  return Object.fromEntries(
    [...block.matchAll(/--([\w-]+):\s*(\d+) (\d+) (\d+);/g)].map(([, name, ...rgb]) => [
      name,
      rgb.map(Number),
    ])
  );
};

const REQUIRED_TOKENS = [
  "canvas", "surface", "inset", "label", "label-secondary", "control-border",
  "accent", "accent-fill", "on-accent", "danger",
];

const light = readTokens();
const missing = REQUIRED_TOKENS.filter((name) => !light[name]);
if (missing.length > 0) {
  console.error(`globals.css の :root に、次のトークンがありません: ${missing.join(", ")}`);
  process.exit(1);
}
const dark = { ...light, ...readTokens("(prefers-color-scheme: dark)") };
const moreLight = { ...light, ...readTokens("(prefers-contrast: more)") };
const moreDark = {
  ...dark,
  ...readTokens("(prefers-contrast: more) and (prefers-color-scheme: dark)"),
};

const luminance = (rgb) =>
  rgb
    .map((value) => value / 255)
    .map((value) => (value <= 0.04045 ? value / 12.92 : ((value + 0.055) / 1.055) ** 2.4))
    .reduce((sum, value, index) => sum + value * [0.2126, 0.7152, 0.0722][index], 0);
const contrast = (a, b) => {
  const [high, low] = [luminance(a), luminance(b)].sort((x, y) => y - x);
  return (high + 0.05) / (low + 0.05);
};
const TINT = 0.12;
const tint = (color, base) => color.map((value, i) => value * TINT + base[i] * (1 - TINT));

for (const [theme, tokens] of Object.entries({ light, dark, moreLight, moreDark })) {
  const check = (name, foreground, background, minimum) => {
    const ratio = contrast(foreground, background);
    if (ratio < minimum) {
      problems.push(`globals.css ${theme}: ${name} は ${ratio.toFixed(2)}:1（基準 ${minimum}:1）`);
    }
  };
  for (const base of ["canvas", "surface", "inset"]) {
    for (const text of ["label", "label-secondary", "accent", "danger"]) {
      check(`${text} / ${base}`, tokens[text], tokens[base], 4.5);
    }
    check(`control-border / ${base}`, tokens["control-border"], tokens[base], 3);
  }
  check("label と surface の反転", tokens.surface, tokens.label, 4.5);
  check("on-accent / accent-fill", tokens["on-accent"], tokens["accent-fill"], 4.5);
  for (const name of Object.keys(tokens)) {
    if (!/^(accent|danger|status-.+)$/.test(name)) continue;
    for (const base of ["canvas", "surface"]) {
      check(`${name} / ${base} に重ねた淡い背景`, tokens[name], tint(tokens[name], tokens[base]), 4.5);
    }
  }
}

if (problems.length > 0) {
  console.error(problems.join("\n"));
  console.error(`\n${problems.length} 件の違反があります。`);
  process.exit(1);
}
console.log("違反はありません。");
