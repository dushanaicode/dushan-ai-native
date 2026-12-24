import type { ModuleManifest } from "@/core/contracts/module";

export const serverManifest: ModuleManifest = {
  id: "server",
  basePath: "/server",
  nav: [],
  routes: [],
  devPages: [],
  settings: [
    {
      id: "server",
      labelKey: "server.settings.title",
      order: 15,
      Component: () =>
        import("./server-settings").then((m) => ({
          default: m.ServerSettings,
        })),
    },
  ],
  headerWidgets: [],
  workbenchObjects: [],
  workbenchPanels: [],
  fileTargets: [],
};
