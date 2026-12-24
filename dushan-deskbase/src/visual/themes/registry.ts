import type { ThemeStyle } from "@/lib/generated/ThemeStyle";

export type VisualTheme = Readonly<{
  id: ThemeStyle;
}>;

/**
 * 主题注册表，只由 app 与本层的设置组件读取。新增主题：在 desktop 的
 * `ThemeStyle` 与原生底色表登记，运行 `pnpm generate` 并更新 `public/appearance.js`，
 * 再在这里加一项，提供 `themes/<id>/theme.css`、缩略图样式和两种语言的名称与说明。
 */
export const VISUAL_THEMES: Readonly<Record<ThemeStyle, VisualTheme>> = {
  standard: { id: "standard" },
};
