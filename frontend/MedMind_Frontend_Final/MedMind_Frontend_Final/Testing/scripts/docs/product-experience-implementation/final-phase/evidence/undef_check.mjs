// Undeclared-identifier check ("no-undef") for the frontend source, using the Babel parser/traverse that Vite's
// React plugin already installs (no new dependency). A reference to a name that is neither declared in an
// enclosing scope, imported, nor a known browser/JS global is reported — the build alone does not catch these,
// they only fail at run time. Developer QA tool; read-only.
// Usage: node undef_check.mjs <frontend-root>
import fs from 'node:fs'
import path from 'node:path'
import { createRequire } from 'node:module'

const root = path.resolve(process.argv[2] || '.')
const require = createRequire(path.join(root, 'package.json'))
const { parse } = require('@babel/parser')
const traverse = require('@babel/traverse').default

const GLOBALS = new Set(Object.getOwnPropertyNames(globalThis).concat([
  'window', 'document', 'navigator', 'localStorage', 'sessionStorage', 'location', 'history', 'getComputedStyle',
  'requestAnimationFrame', 'cancelAnimationFrame', 'matchMedia', 'IntersectionObserver', 'ResizeObserver',
  'MutationObserver', 'HTMLElement', 'Element', 'Node', 'NodeFilter', 'Event', 'CustomEvent', 'KeyboardEvent',
  'File', 'FileReader', 'Blob', 'Image', 'alert', 'confirm', 'prompt', 'print', 'open', 'close', 'screen', 'innerWidth',
  'innerHeight', 'scrollTo', 'scrollY', 'performance', 'crypto', 'fetch', 'Intl', 'console', 'process', 'import',
  'undefined', 'NaN', 'Infinity', 'arguments', 'React', 'globalThis', 'self', 'top', 'parent', 'frames', 'getSelection',
  'DOMException', 'AbortController', 'structuredClone', 'queueMicrotask', 'URL', 'URLSearchParams', 'TextEncoder', 'TextDecoder'
]))

const files = []
const walk = d => fs.readdirSync(d, { withFileTypes: true }).forEach(e => {
  const p = path.join(d, e.name)
  if (e.isDirectory()) walk(p)
  else if (/\.(jsx?|mjs)$/.test(e.name)) files.push(p)
})
walk(path.join(root, 'src'))

let problems = 0
for (const f of files) {
  const code = fs.readFileSync(f, 'utf8')
  let ast
  try {
    ast = parse(code, { sourceType: 'module', plugins: ['jsx'] })
  } catch (e) {
    console.log(`${path.relative(root, f)}: PARSE ERROR ${e.message}`); problems++; continue
  }
  traverse(ast, {
    ReferencedIdentifier(p) {
      const name = p.node.name
      if (p.parentPath.isJSXMemberExpression() && p.parentPath.node.property === p.node) return
      if (p.isJSXIdentifier() && /^[a-z]/.test(name)) return // intrinsic element (div, span …)
      if (p.scope.hasBinding(name, true) || GLOBALS.has(name)) return
      console.log(`${path.relative(root, f)}:${p.node.loc.start.line}  '${name}' is not defined`)
      problems++
    }
  })
}
console.log(`${files.length} files checked · ${problems} undeclared reference(s)`)
process.exit(problems ? 1 : 0)
