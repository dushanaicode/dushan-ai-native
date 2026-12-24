import { readFileSync } from 'node:fs'
import { defineConfig, loadEnv } from 'vite'
import uni from '@dcloudio/vite-plugin-uni'
import { notices } from './scripts/notices.mjs'

// 会员接口只返回已保存地址的地区名。沿用同一份行政区划表的省、市、区行。
const areas = readFileSync('../dushan-backend/framework/starter_ip/resources/area.csv', 'utf8')
  .split(/\r?\n/)
  .filter((row) => /^\d{6},[^,]+,[234],\d+$/.test(row))
  .map((row) => {
    const [id, name, , parent] = row.split(',')
    return [Number(id), name, Number(parent)]
  })

export default defineConfig(({ command, mode }) => {
  const h5 = process.env.UNI_PLATFORM === 'h5'
  const proxy = h5 && command === 'serve'
  const { VITE_API_ORIGIN: origin } = loadEnv(mode, process.cwd())
  if (!origin || !/^https?:\/\//.test(origin) || new URL(origin).origin !== origin) {
    throw new Error('Set VITE_API_ORIGIN to an HTTP(S) origin without a path.')
  }
  return {
    plugins: [uni(), notices()],
    css: {
      postcss: {
        plugins: [
          {
            postcssPlugin: 'mall-wot-font',
            AtRule: {
              'font-face'(rule) {
                if (
                  !rule.nodes.some(
                    (d) => d.type === 'decl' && d.prop === 'font-family' && d.value.includes('wd-icons')
                  )
                )
                  return
                rule.walkDecls('src', (src) => {
                  if (!src.value.includes('https://')) return
                  // H5 保留组件自带的本地声明。微信 WXSS 不能直接引用包内 TTF。
                  if (h5) {
                    rule.remove()
                    return
                  }
                  const font = readFileSync('node_modules/wot-design-uni/components/wd-icon/wd-icons.ttf')
                  src.value = `url("data:font/ttf;base64,${font.toString('base64')}") format("truetype")`
                })
              },
            },
          },
        ],
      },
    },
    define: {
      __API__: JSON.stringify(proxy ? '/app-api' : origin + '/app-api'),
      __TERMINAL__: JSON.stringify(h5 ? '20' : '10'),
      __AREAS__: JSON.stringify(areas),
    },
    server: {
      host: '127.0.0.1',
      strictPort: true,
      proxy: { '/app-api': { target: origin, changeOrigin: true } },
    },
  }
})
