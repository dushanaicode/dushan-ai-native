import type { ModuleManifest } from "@/core/contracts/module";

export const payManifest: ModuleManifest = {
  id: "pay",
  basePath: "/pay",
  requiresServerAuth: true,
  nav: [
    {
      kind: "leaf",
      id: "pay",
      path: "/pay",
      label: "nav.pay",
      iconId: "jobs",
    },
  ],
  routes: [
    {
      path: "/pay",
      Component: () =>
        import("./pay-page").then((m) => ({
          default: m.PayPage,
        })),
    },
  ],
  devPages: [],
  settings: [],
  headerWidgets: [],
  workbenchObjects: [],
  workbenchPanels: [],
  fileTargets: [],
};
