import type { ModuleManifest } from "@/core/contracts/module";
import { accountManifest } from "@/modules/account/manifest";
import { announcementManifest } from "@/modules/announcement/manifest";
import { customerServiceManifest } from "@/modules/customerservice/manifest";
import { demoManifest } from "@/modules/demo/manifest";
import { devtoolsManifest } from "@/modules/devtools/manifest";
import { filesManifest } from "@/modules/files/manifest";
import { inboxManifest } from "@/modules/inbox/manifest";
import { notifyManifest } from "@/modules/notify/manifest";
import { payManifest } from "@/modules/pay/manifest";
import { profileManifest } from "@/modules/profile/manifest";
import { serverManifest } from "@/modules/server/manifest";
import { tradeManifest } from "@/modules/trade/manifest";

export const manifests: readonly ModuleManifest[] = [
  accountManifest,
  notifyManifest,
  filesManifest,
  devtoolsManifest,
  demoManifest,
  serverManifest,
  profileManifest,
  inboxManifest,
  announcementManifest,
  customerServiceManifest,
  payManifest,
  tradeManifest,
];
