import { createApp } from 'vue';

import { describe, expect, it } from 'vitest';

import { setupI18n } from '../../dushan-frontend/apps/web-ele/src/locales';
import { parseBackendMenus } from '../../dushan-frontend/apps/web-ele/src/router/backend-menu';
import { menusToRoutes } from '../../dushan-frontend/apps/web-ele/src/router/menu-adapter';
import { buildMenuTree } from '../../dushan-frontend/apps/web-ele/src/views/system/menu/data';

const Page = { render: () => null };
const pageMap = {
  '../views/_core/fallback/coming-soon.vue': async () => ({ default: Page }),
  '../views/biz/report/index.vue': async () => ({ default: Page }),
  '../views/infra/codegen/edit/index.vue': async () => ({ default: Page }),
  '../views/infra/codegen/index.vue': async () => ({ default: Page }),
};
const layouts = {
  ExternalLinkView: async () => Page,
  IFrameView: async () => Page,
  RouterView: async () => Page,
};

describe('有效菜单分组投影与菜单树循环保护', () => {
  it('专属父页降级为无权分组后，子页可见且不暴露专属页面组件或隐藏子页', () => {
    const backendMenus = [
      {
        children: [
          {
            children: null,
            component: 'biz/report/index',
            icon: 'ep:document',
            id: '11',
            keepAlive: true,
            kind: 'page',
            name: '业务子页',
            path: 'report',
            url: null,
            visible: true,
          },
        ],
        component: '',
        icon: 'ep:lock',
        id: '10',
        keepAlive: false,
        kind: 'group',
        name: '代码生成分组',
        path: '/codegen-group',
        url: null,
        visible: true,
      },
    ];

    const parsed = parseBackendMenus(backendMenus);
    const routes = menusToRoutes(parsed, pageMap, layouts, new Set(['/']));
    expect(routes).toHaveLength(1);
    expect(routes[0]?.component).toBe('RouterView');
    expect(routes[0]?.redirect).toBe('/codegen-group/report');
    expect(routes[0]?.children).toHaveLength(1);
    expect(routes[0]?.children?.[0]).toMatchObject({
      component: '/biz/report/index.vue',
      name: 'menu-11',
      path: '/codegen-group/report',
    });
  });

  it('菜单表单上级树构造拒绝重复编号与循环父级并隐藏被编辑节点子树', async () => {
    await setupI18n(createApp(() => null));
    const baseItem = {
      alwaysShow: true,
      component: '',
      componentName: '',
      createTime: '2026-01-01 00:00:00',
      dataPermission: false,
      icon: 'ep:menu',
      keepAlive: true,
      kind: 'group' as const,
      path: '/a',
      permission: '',
      sort: 1,
      status: 1,
      url: null,
      visible: true,
    };

    expect(() =>
      buildMenuTree([
        { ...baseItem, id: '1', name: '甲', parentId: '2' },
        { ...baseItem, id: '2', name: '乙', parentId: '1' },
      ]),
    ).toThrow(/循环/);

    expect(() =>
      buildMenuTree([
        { ...baseItem, id: '1', name: '甲', parentId: '0' },
        { ...baseItem, id: '1', name: '重复甲', parentId: '0' },
      ]),
    ).toThrow(/重复/);

    expect(() =>
      buildMenuTree([
        { ...baseItem, id: '1', name: '缺父节点', parentId: undefined as any },
      ]),
    ).toThrow(/父节点/);

    const tree = buildMenuTree(
      [
        { ...baseItem, id: '1', name: '顶级', parentId: '0' },
        { ...baseItem, id: '2', name: '待编辑节点', parentId: '1' },
        { ...baseItem, id: '3', name: '子节点', parentId: '2' },
        { ...baseItem, id: '4', name: '同级节点', parentId: '1' },
      ],
      '2',
    );
    expect(tree).toHaveLength(1);
    expect(tree[0]?.children?.map((n) => n.id)).toEqual(['4']);
  });
});
