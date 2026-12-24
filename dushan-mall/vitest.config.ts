import { createRequire } from 'node:module'
import { defineConfig } from 'vitest/config'

// 使用 uni 编译链已锁定的 Vue 插件，直接验证页面事件和输入锁定。
const requireUni = createRequire(createRequire(import.meta.url).resolve('@dcloudio/vite-plugin-uni'))
const vue = requireUni('@vitejs/plugin-vue')

export default defineConfig({
  plugins: [
    vue({
      template: {
        compilerOptions: { isCustomElement: (tag: string) => ['view', 'text', 'image'].includes(tag) },
      },
    }),
  ],
  test: { testTransformMode: { web: ['**/pages.test.js'] } },
  define: {
    __AREAS__: '[]',
    __API__: JSON.stringify('https://mall.invalid/app-api'),
  },
})
