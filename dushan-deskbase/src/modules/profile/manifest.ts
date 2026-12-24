import type { ModuleManifest } from "@/core/contracts/module";

export const profileManifest: ModuleManifest = {
  id: "profile",
  basePath: "/profile",
  requiresServerAuth: true,
  nav: [
    {
      kind: "leaf",
      id: "profile",
      path: "/profile",
      label: "nav.profile",
      iconId: "profile",
    },
  ],
  routes: [
    {
      path: "/profile",
      Component: () =>
        import("./profile-page").then((m) => ({ default: m.ProfilePage })),
    },
  ],
  devPages: [],
  settings: [],
  headerWidgets: [],
  workbenchObjects: [],
  workbenchPanels: [],
  fileTargets: [],
};
