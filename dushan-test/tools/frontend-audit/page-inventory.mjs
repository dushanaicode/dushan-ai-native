import { existsSync } from 'node:fs';
import { join } from 'node:path';

import { atomicWriteJson, readOwnedJson } from './evidence.mjs';

export async function ensureMenus(api, { refresh = false } = {}) {
  const path = join(api.work, 'menus.json');
  const meta = { ...api.stateMeta(), principal: api.expectedPrincipal };
  if (!refresh && existsSync(path)) {
    const { menus } = await readOwnedJson(path, meta);
    api.assert.ok(Array.isArray(menus), 'menus.json 缺少菜单数组');
    return menus;
  }
  await api.goto('/home');
  const { menus } = await api.verifyPrincipal();
  api.assert.ok(Array.isArray(menus), 'get-permission-info 缺少有效 menus 数组');
  await atomicWriteJson(path, { _meta: meta, menus });
  return menus;
}

export async function ensurePageInventory(api, { refresh = false } = {}) {
  const inventoryPath = join(api.work, 'page-inventory.json');
  const meta = { ...api.stateMeta(), principal: api.expectedPrincipal };
  if (!refresh && existsSync(inventoryPath)) {
    const { entries } = await readOwnedJson(inventoryPath, meta);
    api.assert.ok(Array.isArray(entries) && entries.length > 0, '页面清单无效');
    return entries;
  }
  const menus = await ensureMenus(api, { refresh });
  const entries = [
    { name: '首页', path: '/home' },
    { name: '个人中心', path: '/profile' },
  ];
  function visit(nodes, prefix) {
    for (const node of nodes) {
      const path = node.path.startsWith('/')
        ? node.path
        : `${prefix}/${node.path}`;
      if (node.kind === 'page') {
        entries.push({ name: node.name, path, component: node.component });
      }
      if (node.children) visit(node.children, path);
    }
  }
  visit(menus, '');
  await atomicWriteJson(inventoryPath, { _meta: meta, entries });
  return entries;
}
