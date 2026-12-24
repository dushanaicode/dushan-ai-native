import { useTranslation } from "react-i18next";
import { useSearchParams } from "react-router";
import { PageHeader, Tabs, TabsContent, TabsList, TabsTrigger } from "@/kit";
import { ProfileDeletionTab } from "./profile-deletion-tab";
import { ProfileDevicesTab } from "./profile-devices-tab";
import { ProfileInfoTab } from "./profile-info-tab";
import { ProfilePasswordTab } from "./profile-password-tab";
import { ProfilePointsTab } from "./profile-points-tab";

type ProfileTab = "info" | "points" | "password" | "devices" | "deletion";

function parseProfileTab(value: string | null): ProfileTab {
  if (
    value === "points" ||
    value === "password" ||
    value === "devices" ||
    value === "deletion"
  ) {
    return value;
  }
  return "info";
}

export function ProfilePage() {
  const { t } = useTranslation();
  const [searchParams, setSearchParams] = useSearchParams();
  const activeTab = parseProfileTab(searchParams.get("tab"));

  function handleTabChange(nextValue: string) {
    const nextTab = parseProfileTab(nextValue);
    const nextParams = new URLSearchParams(searchParams);
    nextParams.set("tab", nextTab);
    setSearchParams(nextParams, { replace: true });
  }

  return (
    <section className="mx-auto max-w-4xl space-y-6 p-page">
      <PageHeader
        title={t("profile.title")}
        description={t("profile.description")}
      />
      <Tabs value={activeTab} onValueChange={handleTabChange}>
        <TabsList>
          <TabsTrigger value="info">{t("profile.tabs.info")}</TabsTrigger>
          <TabsTrigger value="points">{t("profile.tabs.points")}</TabsTrigger>
          <TabsTrigger value="password">
            {t("profile.tabs.password")}
          </TabsTrigger>
          <TabsTrigger value="devices">{t("profile.tabs.devices")}</TabsTrigger>
          <TabsTrigger value="deletion">
            {t("profile.tabs.deletion")}
          </TabsTrigger>
        </TabsList>
        <TabsContent value="info">
          <ProfileInfoTab />
        </TabsContent>
        <TabsContent value="points">
          <ProfilePointsTab />
        </TabsContent>
        <TabsContent value="password">
          <ProfilePasswordTab />
        </TabsContent>
        <TabsContent value="devices">
          <ProfileDevicesTab />
        </TabsContent>
        <TabsContent value="deletion">
          <ProfileDeletionTab />
        </TabsContent>
      </Tabs>
    </section>
  );
}
