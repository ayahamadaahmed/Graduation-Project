// Nested-component check: lists React components (capitalised functions that return JSX) declared inside another
// component's body AND rendered as an element (<Name />). Such a component gets a new identity on every render of
// its parent, so React unmounts and remounts it — the cause of D-1 (the consultation demo controls closing on every
// timer tick). Capitalised helpers that are only called as functions (Name(...)) create no component identity; they
// are listed separately as information.
// Uses the Babel parser/traverse already installed by Vite's React plugin (no new dependency). Read-only QA tool.
// Usage: node nested_components.mjs <frontend-root>
import fs from 'node:fs'
import path from 'node:path'
import { createRequire } from 'node:module'

const root = path.resolve(process.argv[2] || '.')
const require = createRequire(path.join(root, 'package.json'))
const { parse } = require('@babel/parser')
const traverse = require('@babel/traverse').default

const files = []
const walk = d => fs.readdirSync(d, { withFileTypes: true }).forEach(e => {
  const p = path.join(d, e.name)
  if (e.isDirectory()) walk(p)
  else if (/\.jsx?$/.test(e.name)) files.push(p)
})
walk(path.join(root, 'src'))

const isCap = n => typeof n === 'string' && /^[A-Z]/.test(n)
const fnName = p => {
  if (p.isFunctionDeclaration()) return p.node.id && p.node.id.name
  if ((p.isArrowFunctionExpression() || p.isFunctionExpression()) && p.parentPath.isVariableDeclarator()) return p.parentPath.node.id.name
  return null
}
const returnsJSX = p => {
  let found = false
  p.traverse({
    JSXElement(q) { if (q.getFunctionParent() === p) { found = true; q.stop() } },
    JSXFragment(q) { if (q.getFunctionParent() === p) { found = true; q.stop() } }
  })
  return found
}

const hits = [], helpers = []
for (const f of files) {
  const code = fs.readFileSync(f, 'utf8')
  const ast = parse(code, { sourceType: 'module', plugins: ['jsx'] })
  traverse(ast, {
    'FunctionDeclaration|ArrowFunctionExpression|FunctionExpression'(p) {
      const name = fnName(p)
      if (!isCap(name) || !returnsJSX(p)) return
      let up = p.getFunctionParent() && p.parentPath.getFunctionParent()
      while (up) {
        const outer = fnName(up)
        if (isCap(outer) && returnsJSX(up)) {
          const line = `${path.relative(root, f)}:${p.node.loc.start.line}  ${name}  (inside ${outer})`
          if (new RegExp(`<${name}[\\s/>]`).test(code)) hits.push(line); else helpers.push(line + '  · called as a function')
          break
        }
        up = up.parentPath && up.parentPath.getFunctionParent()
      }
    }
  })
}
hits.forEach(h => console.log('NESTED  ' + h))
helpers.forEach(h => console.log('helper  ' + h))
console.log(`${files.length} files checked · ${hits.length} component(s) declared inside another component and rendered as an element · ${helpers.length} render helper(s)`)
