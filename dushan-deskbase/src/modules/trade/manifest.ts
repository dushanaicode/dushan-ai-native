import type { ModuleManifest } from "@/core/contracts/module";

export const tradeManifest: ModuleManifest = {
  id: "trade",
  basePath: "/trade",
  requiresServerAuth: true,
  nav: [
    {
      kind: "leaf",
      id: "trade",
      path: "/trade",
      label: "nav.trade",
      iconId: "shop",
    },
    {
      kind: "leaf",
      id: "trade-orders",
      path: "/trade/orders",
      label: "nav.orders",
      iconId: "orders",
    },
  ],
  routes: [
    {
      path: "/trade",
      Component: () =>
        import("./products").then((m) => ({ default: m.ProductsPage })),
    },
    {
      path: "/trade/orders",
      Component: () =>
        import("./orders").then((m) => ({ default: m.OrdersPage })),
    },
  ],
  devPages: [],
  settings: [],
  headerWidgets: [
    {
      id: "trade.pending",
      order: 6,
      Component: () =>
        import("./shared").then((m) => ({ default: m.TradeReminder })),
    },
  ],
  workbenchObjects: [],
  workbenchPanels: [],
  fileTargets: [],
};
