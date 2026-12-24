import type { ModuleManifest } from "@/core/contracts/module";

export const announcementManifest: ModuleManifest = {
  id: "announcement",
  basePath: "/announcement",
  requiresServerAuth: true,
  nav: [
    {
      kind: "leaf",
      id: "announcement",
      path: "/announcement",
      label: "nav.announcement",
      iconId: "announcement",
    },
  ],
  routes: [
    {
      path: "/announcement",
      Component: () =>
        import("./announcement-page").then((m) => ({
          default: m.AnnouncementPage,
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
