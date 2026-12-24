import type { ModuleManifest } from "@/core/contracts/module";

export const inboxManifest: ModuleManifest = {
  id: "inbox",
  basePath: "/inbox",
  requiresServerAuth: true,
  nav: [
    {
      kind: "leaf",
      id: "inbox",
      path: "/inbox",
      label: "nav.inbox",
      iconId: "inbox",
    },
  ],
  routes: [
    {
      path: "/inbox",
      Component: () =>
        import("./inbox-page").then((m) => ({
          default: m.InboxPage,
        })),
    },
  ],
  devPages: [],
  settings: [],
  headerWidgets: [
    {
      id: "inbox.badge",
      order: 5,
      Component: () =>
        import("./inbox-widget").then((m) => ({
          default: m.InboxHeaderWidget,
        })),
    },
  ],
  workbenchObjects: [],
  workbenchPanels: [],
  fileTargets: [],
};
