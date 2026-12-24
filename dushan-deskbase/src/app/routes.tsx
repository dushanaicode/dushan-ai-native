import { useTranslation } from "react-i18next";
import { Link, Route, Routes } from "react-router";
import type { SectionDirectory } from "@/core/contracts/settings";
import { moduleRoutes } from "@/core/module-directory";
import { useServerSession } from "@/core/server-session";
import { Card, Icon, PageHeader } from "@/kit";
import { buildNavTree, navLeaves } from "@/shell";
import { useShellEnvironment } from "@/shell/shell-context";
import { ModuleGate } from "./module-gate";
import { manifests } from "./module-registry";
import { NotFound } from "./not-found";
import { Settings } from "./settings";

function Home() {
  const { t } = useTranslation();
  const { manifests, enabled, auth } = useShellEnvironment();
  const entries = navLeaves(buildNavTree(manifests, enabled, auth)).filter(
    ({ item }) => item.path !== "/",
  );
  // 登录引导负责获取会话。纯本机产品和没有昵称的会员只显示应用名。
  const { data } = useServerSession(false);
  const nickname =
    auth.serverConnected && data?.state === "connected"
      ? data.session?.user.nickname?.trim()
      : undefined;
  return (
    <section className="@container mx-auto flex w-full max-w-5xl flex-col gap-6 py-6">
      <PageHeader
        title={nickname ? t("home.greeting", { nickname }) : t("app.name")}
      />
      <nav
        aria-label={t("nav.home")}
        className="grid grid-cols-2 gap-4 @2xl:grid-cols-3 @4xl:grid-cols-4"
      >
        {entries.map(({ item }) => (
          <Link
            key={item.id}
            to={item.path}
            className="rounded-xl focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring"
          >
            <Card className="h-full items-center justify-center gap-3 px-3 text-center hover:bg-accent">
              <Icon iconId={item.iconId} className="size-6 text-primary" />
              <span className="text-body font-medium wrap-anywhere">
                {t(item.label)}
              </span>
            </Card>
          </Link>
        ))}
      </nav>
    </section>
  );
}

export function AppRoutes({ directory }: { directory: SectionDirectory }) {
  return (
    <Routes>
      <Route path="/" element={<Home />} />
      <Route
        path="/settings/:section?"
        caseSensitive
        element={<Settings directory={directory} />}
      />
      {manifests.flatMap((manifest) =>
        moduleRoutes(manifest).map((route) => (
          <Route
            key={route.path}
            path={route.path}
            caseSensitive
            element={
              <ModuleGate
                moduleId={manifest.id}
                route={route}
                requiresServerAuth={manifest.requiresServerAuth}
              />
            }
          />
        )),
      )}
      <Route path="*" element={<NotFound />} />
    </Routes>
  );
}
