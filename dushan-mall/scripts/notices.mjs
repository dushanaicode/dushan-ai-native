import { readFileSync, readdirSync } from 'node:fs'

// 只收集最终代码块引用的包，按包名和版本去重。发布产物必须携带许可正文。
export function notices() {
  return {
    name: 'mall-notices',
    apply: 'build',
    generateBundle(_, bundle) {
      const packages = new Map()
      for (const chunk of Object.values(bundle)) {
        if (chunk.type !== 'chunk') continue
        for (const id of Object.keys(chunk.modules)) {
          const match = id.replaceAll('\\', '/').match(/^(.*\/node_modules\/(?:@[^/]+\/)?[^/]+)\//)
          if (!match || id.startsWith('\0')) continue
          const root = match[1]
          const pkg = JSON.parse(readFileSync(root + '/package.json', 'utf8'))
          const key = pkg.name + '@' + pkg.version
          if (packages.has(key)) continue
          const files = readdirSync(root)
            .filter((name) => /^(license|notice)(\.(txt|md))?$/i.test(name))
            .sort()
          const body = files.map((file) => readFileSync(root + '/' + file, 'utf8').trim()).join('\n\n')
          if (!body) throw new Error('Missing license: ' + key)
          packages.set(key, body)
        }
      }
      if (!packages.size) throw new Error('No runtime licenses found')
      // 两端平台运行时内联 Vue，单列其上游许可。
      const vue = JSON.parse(readFileSync('node_modules/vue/package.json', 'utf8'))
      packages.set('vue@' + vue.version, readFileSync('node_modules/vue/LICENSE', 'utf8').trim())
      const contents = [...packages.keys()].sort().map((key) => key + '\n\n' + packages.get(key))
      this.emitFile({ type: 'asset', fileName: 'LICENSE', source: readFileSync('../LICENSE') })
      this.emitFile({
        type: 'asset',
        fileName: 'THIRD_PARTY_LICENSES.txt',
        source: contents.join('\n\n') + '\n',
      })
    },
  }
}
