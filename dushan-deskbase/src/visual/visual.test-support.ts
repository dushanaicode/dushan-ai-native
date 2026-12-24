import { readFileSync } from "node:fs";
import { createRequire } from "node:module";
import type { findRule } from "@/kit/styles/styles.test-support";
import type { ThemeStyle } from "@/lib/generated/ThemeStyle";

type Sheet = Parameters<typeof findRule>[0];
const require = createRequire(import.meta.resolve("vite/package.json"));
const { parse }: { parse: (source: string) => Sheet } = require("postcss");

export function themeCss(id: ThemeStyle) {
  return parse(readFileSync(`src/visual/themes/${id}/theme.css`, "utf8"));
}
