import type { ModuleManifest } from "@/core/contracts/module";

export const customerServiceManifest: ModuleManifest = {
  id: "customerservice",
  basePath: "/customer-service",
  requiresServerAuth: true,
  nav: [],
  routes: [],
  devPages: [],
  settings: [],
  headerWidgets: [
    {
      id: "customerservice.chat",
      order: 6,
      Component: () =>
        import("./chat-window").then((m) => ({ default: m.ChatWidget })),
    },
  ],
  workbenchObjects: [],
  workbenchPanels: [],
  fileTargets: [],
};
