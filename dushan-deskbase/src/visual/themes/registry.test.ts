import { expect, it } from "vitest";
import en from "@/core/i18n/en-US.json";
import zh from "@/core/i18n/zh-CN.json";
import {
  contrast,
  declarations,
  findRule,
  rules,
  tokensFor,
} from "@/kit/styles/styles.test-support";
import {
  ACCENTS,
  NATIVE_BACKGROUNDS,
  THEME_STYLES,
} from "@/lib/generated/appearance";
import { themeCss } from "../visual.test-support";
import { VISUAL_THEMES } from "./registry";

const hex = (rgba: readonly number[]) =>
  `#${rgba
    .slice(0, 3)
    .map((value) => value.toString(16).padStart(2, "0"))
    .join("")}`;

it("注册表与生成的主题列表一一对应，名称与说明有两种语言", () => {
  expect(Object.keys(VISUAL_THEMES).sort()).toEqual([...THEME_STYLES].sort());
  for (const id of THEME_STYLES) {
    expect(VISUAL_THEMES[id].id).toBe(id);
    for (const key of [`visual.theme.${id}`, `visual.theme.${id}.description`])
      for (const resource of [zh, en])
        expect(Object.hasOwn(resource, key), key).toBe(true);
  }
});

it("标准主题沿用套件底色", () => {
  for (const mode of ["light", "dark"] as const)
    expect(tokensFor(mode)["--background"]).toBe(
      hex(NATIVE_BACKGROUNDS.standard[mode]),
    );
});

it("标准主题每个强调色在两种明暗下都有主色系，主色文字达到 4.5:1", () => {
  const sheet = themeCss("standard");
  const selectors = rules(sheet).map((rule) => rule.selector);
  for (const accent of ACCENTS.filter((value) => value !== "neutral"))
    for (const dark of [false, true]) {
      const selector = `:root${dark ? ".dark" : ""}[data-theme-style="standard"][data-accent="${accent}"]`;
      expect(selectors).toContain(selector);
      const tokens = declarations(findRule(sheet, selector));
      expect(Object.keys(tokens).sort()).toEqual([
        "--primary",
        "--primary-active",
        "--primary-foreground",
        "--primary-hover",
      ]);
      for (const background of [
        "--primary",
        "--primary-hover",
        "--primary-active",
      ])
        expect(
          contrast(tokens["--primary-foreground"], tokens[background]),
          `${selector} ${background}`,
        ).toBeGreaterThanOrEqual(4.5);
    }
  expect(selectors.some((selector) => selector.includes("neutral"))).toBe(
    false,
  );
});
