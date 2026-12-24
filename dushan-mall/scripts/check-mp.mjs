import { readdirSync, readFileSync, statSync } from 'node:fs'
import { join } from 'node:path'

const dir = 'dist/build/mp-weixin'
let bytes = 0
let scripts = 0
for (const name of readdirSync(dir, { recursive: true })) {
  const file = join(dir, name)
  const info = statSync(file)
  if (!info.isFile()) continue
  bytes += info.size
  if (!name.endsWith('.js')) continue
  scripts++
  const code = readFileSync(file, 'utf8')
  // 平台运行时包含 typeof window 探测。只禁止实际访问浏览器 API。
  if (
    /\b(document|HTMLElement|HTMLDocument|Element\.prototype|localStorage|sessionStorage|DOMParser)\b|\bwindow\s*[.[]|\b(createElement|querySelectorAll|getElementById|eval|Function)\s*\(/.test(
      code
    )
  ) {
    throw new Error('DOM or dynamic code in ' + name)
  }
}
if (scripts === 0 || bytes > 2 * 1024 * 1024) throw new Error('Invalid mini program size: ' + bytes)
console.log(`mp-weixin: ${bytes} bytes, ${scripts} scripts checked`)
