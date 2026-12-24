import { expect, it } from "vitest";
import { testManifest } from "@/core/module-directory.test-support";
import { buildNavTree, findActiveItem, navLeaves } from "./nav-tree";

const auth = {
  authenticated: true,
  developerMode: true,
  mode: "none" as const,
  permissions: ["devtools.job.read"],
};
const Component = async () => ({ default: () => null });
const modules = [
  testManifest({
    nav: [
      {
        kind: "parent",
        id: "jobs",
        label: "任务",
        iconId: "jobs",
        children: [
          {
            kind: "leaf",
            id: "read",
            path: "/jobs",
            label: "读取",
            iconId: "jobs",
            permission: "devtools.job.read",
            shortcut: "$mod+j",
            badge: { kind: "count", value: 2 },
          },
        ],
      },
    ],
    devNavParents: [
      { id: "tools", labelKey: "工具", iconId: "modules", order: 1 },
    ],
    devPages: [
      {
        path: "/devtools/detail",
        Component,
        nav: {
          id: "detail",
          labelKey: "详情",
          iconId: "jobs",
          parentId: "tools",
          order: 1,
        },
      },
    ],
  }),
];
it("最多两级，父项无路径；保留徽标、快捷键与独立 footer", () => {
  const tree = buildNavTree(modules, new Set(["devtools"]), auth);
  expect(tree.groups[0].items[1]).toMatchObject({
    kind: "parent",
    children: [{ shortcut: "$mod+j", badge: { kind: "count", value: 2 } }],
  });
  expect(tree.groups[0].items[1].path).toBeUndefined();
  expect(tree.footer.map(({ id }) => id)).toEqual(["settings"]);
});
it.each([
  { ...auth, permissions: [] },
  { ...auth, authenticated: false },
])("过滤权限叶子并移除空父项", (visibility) => {
  expect(
    buildNavTree(
      modules,
      new Set(["devtools"]),
      visibility,
    ).groups[0].items.map(({ id }) => id),
  ).toEqual(["home"]);
});
it("模块未就绪、停用和开发者门控不泄露导航", () => {
  for (const enabled of [undefined, new Set<string>()])
    expect(
      navLeaves(buildNavTree(modules, enabled, auth)).map(
        ({ item }) => item.id,
      ),
    ).toEqual(["home", "settings"]);
  expect(
    buildNavTree(modules, new Set(["devtools"]), {
      ...auth,
      developerMode: false,
    }).groups,
  ).toHaveLength(1);
});
it("活动页采用最长完整路径前缀，保留父项", () => {
  const tree = buildNavTree(modules, new Set(["devtools"]), auth);
  expect(findActiveItem(tree, "/jobs/123")?.parent?.id).toBe("jobs");
  expect(findActiveItem(tree, "/jobs-extra")).toBeUndefined();
  expect(findActiveItem(tree, "/")?.item.id).toBe("home");
});

it("按 requiresServerAuth 过滤服务器模块导航，本机模块不受影响", () => {
  const localModule = testManifest({
    id: "notify",
    basePath: "/notify",
    nav: [
      {
        kind: "leaf",
        id: "notify.center",
        path: "/notify",
        label: "通知",
        iconId: "inbox",
      },
    ],
    devPages: [],
    workbenchObjects: [],
  });
  const backendModule = testManifest({
    id: "files",
    basePath: "/files",
    requiresServerAuth: true,
    nav: [
      {
        kind: "leaf",
        id: "announcement",
        path: "/files",
        label: "公告",
        iconId: "announcement",
      },
    ],
    devPages: [],
    workbenchObjects: [],
  });
  const enabled = new Set(["notify", "files"]);

  expect(
    navLeaves(buildNavTree([localModule, backendModule], enabled, auth)).map(
      ({ item }) => item.id,
    ),
  ).toEqual(["home", "notify.center", "settings"]);

  expect(
    navLeaves(
      buildNavTree([localModule, backendModule], enabled, {
        ...auth,
        serverConnected: false,
      }),
    ).map(({ item }) => item.id),
  ).toEqual(["home", "notify.center", "settings"]);

  expect(
    navLeaves(
      buildNavTree([localModule, backendModule], enabled, {
        ...auth,
        serverConnected: true,
      }),
    ).map(({ item }) => item.id),
  ).toEqual(["home", "notify.center", "announcement", "settings"]);
});
