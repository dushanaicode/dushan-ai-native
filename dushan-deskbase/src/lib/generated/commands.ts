// 自动生成，勿手改。运行 pnpm generate 更新。

import type { Channel } from "../ipc/invoke";
import { invoke } from "../ipc/invoke";
import type { StreamChannel } from "../ipc/stream";
import type { AnnouncementGetInput } from "./AnnouncementGetInput";
import type { AnnouncementItem } from "./AnnouncementItem";
import type { AnnouncementPageInput } from "./AnnouncementPageInput";
import type { AnnouncementPageResult } from "./AnnouncementPageResult";
import type { AppAbout } from "./AppAbout";
import type { AppModules } from "./AppModules";
import type { AppSettings } from "./AppSettings";
import type { AppSettingsUpdate } from "./AppSettingsUpdate";
import type { ArchiveOperationInput } from "./ArchiveOperationInput";
import type { AuthStatus } from "./AuthStatus";
import type { CaptchaChallenge } from "./CaptchaChallenge";
import type { ChatCurrent } from "./ChatCurrent";
import type { ChatHint } from "./ChatHint";
import type { ChatHistory } from "./ChatHistory";
import type { ChatHistoryInput } from "./ChatHistoryInput";
import type { ChatReceipt } from "./ChatReceipt";
import type { ChatResultInput } from "./ChatResultInput";
import type { ChatScope } from "./ChatScope";
import type { ChatSendInput } from "./ChatSendInput";
import type { ChatWatchInput } from "./ChatWatchInput";
import type { CurrentUser } from "./CurrentUser";
import type { DataStatus } from "./DataStatus";
import type { DemoAttachmentAdd } from "./DemoAttachmentAdd";
import type { DemoAttachmentSave } from "./DemoAttachmentSave";
import type { DemoDraftLease } from "./DemoDraftLease";
import type { DemoDraftOpen } from "./DemoDraftOpen";
import type { DemoDraftSaved } from "./DemoDraftSaved";
import type { DemoDraftWrite } from "./DemoDraftWrite";
import type { DemoExportInput } from "./DemoExportInput";
import type { DemoImportInput } from "./DemoImportInput";
import type { DemoListInput } from "./DemoListInput";
import type { DemoMeasureInput } from "./DemoMeasureInput";
import type { DemoOverview } from "./DemoOverview";
import type { DemoSample } from "./DemoSample";
import type { DemoSampleCreate } from "./DemoSampleCreate";
import type { DemoSampleDraft } from "./DemoSampleDraft";
import type { DemoSampleId } from "./DemoSampleId";
import type { DemoSampleUpdate } from "./DemoSampleUpdate";
import type { DemoSampleVersion } from "./DemoSampleVersion";
import type { DiagnosticExportInput } from "./DiagnosticExportInput";
import type { FileAddInput } from "./FileAddInput";
import type { FileArtifact } from "./FileArtifact";
import type { FileDelete } from "./FileDelete";
import type { FileId } from "./FileId";
import type { FileIngressClaim } from "./FileIngressClaim";
import type { FileIngressDismiss } from "./FileIngressDismiss";
import type { FileIngressId } from "./FileIngressId";
import type { FileIngressSnapshot } from "./FileIngressSnapshot";
import type { FileListInput } from "./FileListInput";
import type { FilePicked } from "./FilePicked";
import type { FilePickInput } from "./FilePickInput";
import type { FilePreview } from "./FilePreview";
import type { FilePurposes } from "./FilePurposes";
import type { FileSaveInput } from "./FileSaveInput";
import type { FileSummary } from "./FileSummary";
import type { FileTextPage } from "./FileTextPage";
import type { FileTextPageInput } from "./FileTextPageInput";
import type { InboxIdInput } from "./InboxIdInput";
import type { InboxListInput } from "./InboxListInput";
import type { InboxMarkAllReadInput } from "./InboxMarkAllReadInput";
import type { InboxMessage } from "./InboxMessage";
import type { InboxNotifyInput } from "./InboxNotifyInput";
import type { InboxPage } from "./InboxPage";
import type { InboxReadInput } from "./InboxReadInput";
import type { JobDetail } from "./JobDetail";
import type { JobEvent } from "./JobEvent";
import type { JobId } from "./JobId";
import type { JobListInput } from "./JobListInput";
import type { JobResolve } from "./JobResolve";
import type { JobSnapshot } from "./JobSnapshot";
import type { JobSubmitted } from "./JobSubmitted";
import type { JobSummary } from "./JobSummary";
import type { KeyboardSettings } from "./KeyboardSettings";
import type { KeyboardUpdate } from "./KeyboardUpdate";
import type { KickoutDeviceInput } from "./KickoutDeviceInput";
import type { LoginInput } from "./LoginInput";
import type { NativeSettings } from "./NativeSettings";
import type { NativeSettingsChange } from "./NativeSettingsChange";
import type { NetworkSettings } from "./NetworkSettings";
import type { NetworkSettingsUpdate } from "./NetworkSettingsUpdate";
import type { NotificationItem } from "./NotificationItem";
import type { NotificationListInput } from "./NotificationListInput";
import type { NotificationReadInput } from "./NotificationReadInput";
import type { NotifyTestResult } from "./NotifyTestResult";
import type { OnlineDevice } from "./OnlineDevice";
import type { OpenKnownTargetInput } from "./OpenKnownTargetInput";
import type { OperationCancelInput } from "./OperationCancelInput";
import type { OperationProgress } from "./OperationProgress";
import type { Page } from "./Page";
import type { ParamEntry } from "./ParamEntry";
import type { PasswordInput } from "./PasswordInput";
import type { PasswordPolicy } from "./PasswordPolicy";
import type { PasswordProof } from "./PasswordProof";
import type { PayGetInput } from "./PayGetInput";
import type { PayOrder } from "./PayOrder";
import type { PayPageInput } from "./PayPageInput";
import type { PayPageResult } from "./PayPageResult";
import type { PaySubmitInput } from "./PaySubmitInput";
import type { PaySubmitResult } from "./PaySubmitResult";
import type { PayVersionInput } from "./PayVersionInput";
import type { ProfileAvatarUploadInput } from "./ProfileAvatarUploadInput";
import type { ProfileDeletionRequestInput } from "./ProfileDeletionRequestInput";
import type { ProfileDeletionSmsSendInput } from "./ProfileDeletionSmsSendInput";
import type { ProfileLevelThreshold } from "./ProfileLevelThreshold";
import type { ProfilePasswordSmsSendInput } from "./ProfilePasswordSmsSendInput";
import type { ProfilePasswordUpdateInput } from "./ProfilePasswordUpdateInput";
import type { ProfilePointPage } from "./ProfilePointPage";
import type { ProfilePointPageInput } from "./ProfilePointPageInput";
import type { ProfileSessionInput } from "./ProfileSessionInput";
import type { ProfileSignInReward } from "./ProfileSignInReward";
import type { ProfileSignInSummary } from "./ProfileSignInSummary";
import type { ProfileUpdateInput } from "./ProfileUpdateInput";
import type { ProfileWriteResult } from "./ProfileWriteResult";
import type { ReclaimReport } from "./ReclaimReport";
import type { RecoverInput } from "./RecoverInput";
import type { RecoverResult } from "./RecoverResult";
import type { RecoveryCodes } from "./RecoveryCodes";
import type { RecoveryRemaining } from "./RecoveryRemaining";
import type { RestoreAccepted } from "./RestoreAccepted";
import type { RestoreCommitInput } from "./RestoreCommitInput";
import type { RestorePlan } from "./RestorePlan";
import type { ScheduleId } from "./ScheduleId";
import type { ScheduleSnapshot } from "./ScheduleSnapshot";
import type { ServerCaptcha } from "./ServerCaptcha";
import type { ServerCaptchaCheckInput } from "./ServerCaptchaCheckInput";
import type { ServerCaptchaGetInput } from "./ServerCaptchaGetInput";
import type { ServerLoginInput } from "./ServerLoginInput";
import type { ServerLogoutInput } from "./ServerLogoutInput";
import type { ServerLogoutResult } from "./ServerLogoutResult";
import type { ServerPasswordResetInput } from "./ServerPasswordResetInput";
import type { ServerSession } from "./ServerSession";
import type { ServerSessionStatus } from "./ServerSessionStatus";
import type { ServerSmsLoginInput } from "./ServerSmsLoginInput";
import type { ServerSmsSendInput } from "./ServerSmsSendInput";
import type { SettingListInput } from "./SettingListInput";
import type { SettingResetInput } from "./SettingResetInput";
import type { SettingSetInput } from "./SettingSetInput";
import type { StreamCancel } from "./StreamCancel";
import type { TradeApplied } from "./TradeApplied";
import type { TradeCancelInput } from "./TradeCancelInput";
import type { TradeCreated } from "./TradeCreated";
import type { TradeCreateInput } from "./TradeCreateInput";
import type { TradeGetInput } from "./TradeGetInput";
import type { TradeOrderDetail } from "./TradeOrderDetail";
import type { TradeOrderPage } from "./TradeOrderPage";
import type { TradeOrderPageInput } from "./TradeOrderPageInput";
import type { TradePageInput } from "./TradePageInput";
import type { TradeProductDetail } from "./TradeProductDetail";
import type { TradeProductPage } from "./TradeProductPage";
import type { TradeReceiveInput } from "./TradeReceiveInput";
import type { TradeRefundInput } from "./TradeRefundInput";
import type { UpdateDownloadInput } from "./UpdateDownloadInput";
import type { UpdateInstallInput } from "./UpdateInstallInput";
import type { UpdateState } from "./UpdateState";
import type { UserPasswordChange } from "./UserPasswordChange";
import type { UserProfile } from "./UserProfile";
import type { UserProfileUpdate } from "./UserProfileUpdate";
import type { WindowCloseDecision } from "./WindowCloseDecision";
import type { WindowEditDecision } from "./WindowEditDecision";
import type { WindowEditState } from "./WindowEditState";
import type { WindowEvent } from "./WindowEvent";
import type { WorkbenchResetLayout } from "./WorkbenchResetLayout";
import type { WorkbenchSnapshot } from "./WorkbenchSnapshot";
import type { WorkbenchUpdate } from "./WorkbenchUpdate";

export function demoDraftOpen(input: DemoDraftOpen): Promise<DemoSampleDraft> {
  return invoke<DemoSampleDraft>("demo_draft_open", { input });
}

export function demoDraftWrite(input: DemoDraftWrite): Promise<DemoDraftSaved> {
  return invoke<DemoDraftSaved>("demo_draft_write", { input });
}

export function demoDraftCommit(input: DemoDraftLease): Promise<DemoSample> {
  return invoke<DemoSample>("demo_draft_commit", { input });
}

export function demoDraftDiscard(input: DemoDraftLease): Promise<null> {
  return invoke<null>("demo_draft_discard", { input });
}

export function demoOverviewGet(): Promise<DemoOverview> {
  return invoke<DemoOverview>("demo_overview_get");
}

export function demoSampleList(
  input: DemoListInput,
): Promise<Page<DemoSample>> {
  return invoke<Page<DemoSample>>("demo_sample_list", { input });
}

export function demoSampleGet(input: DemoSampleId): Promise<DemoSample> {
  return invoke<DemoSample>("demo_sample_get", { input });
}

export function demoSampleCreate(input: DemoSampleCreate): Promise<DemoSample> {
  return invoke<DemoSample>("demo_sample_create", { input });
}

export function demoSampleUpdate(input: DemoSampleUpdate): Promise<DemoSample> {
  return invoke<DemoSample>("demo_sample_update", { input });
}

export function demoSampleDelete(input: DemoSampleVersion): Promise<null> {
  return invoke<null>("demo_sample_delete", { input });
}

export function demoSampleExport(
  input: DemoExportInput,
): Promise<JobSubmitted> {
  return invoke<JobSubmitted>("demo_sample_export", { input });
}

export function demoSampleImport(
  input: DemoImportInput,
): Promise<JobSubmitted> {
  return invoke<JobSubmitted>("demo_sample_import", { input });
}

export function demoMeasureStart(
  input: DemoMeasureInput,
): Promise<JobSubmitted> {
  return invoke<JobSubmitted>("demo_measure_start", { input });
}

export function demoAttachmentAdd(
  input: DemoAttachmentAdd,
): Promise<DemoSample> {
  return invoke<DemoSample>("demo_attachment_add", { input });
}

export function demoAttachmentPreview(
  input: DemoSampleId,
): Promise<FilePreview> {
  return invoke<FilePreview>("demo_attachment_preview", { input });
}

export function demoAttachmentSave(input: DemoAttachmentSave): Promise<null> {
  return invoke<null>("demo_attachment_save", { input });
}

export function demoAttachmentRemove(
  input: DemoSampleVersion,
): Promise<DemoSample> {
  return invoke<DemoSample>("demo_attachment_remove", { input });
}

export function appOperationCancel(input: OperationCancelInput): Promise<null> {
  return invoke<null>("app_operation_cancel", { input });
}

export function appWindowMinimize(): Promise<null> {
  return invoke<null>("app_window_minimize");
}

export function appWindowToggleMaximize(): Promise<null> {
  return invoke<null>("app_window_toggle_maximize");
}

export function appWindowStartDragging(): Promise<null> {
  return invoke<null>("app_window_start_dragging");
}

export function appWindowClose(): Promise<null> {
  return invoke<null>("app_window_close");
}

export function appWindowCloseDecide(
  input: WindowCloseDecision,
): Promise<null> {
  return invoke<null>("app_window_close_decide", { input });
}

export function appWindowWatch(onEvent: Channel<WindowEvent>): Promise<null> {
  return invoke<null>("app_window_watch", { onEvent });
}

export function appWindowEditState(input: WindowEditState): Promise<null> {
  return invoke<null>("app_window_edit_state", { input });
}

export function appWindowEditDecide(input: WindowEditDecision): Promise<null> {
  return invoke<null>("app_window_edit_decide", { input });
}

export function appOpenKnownTarget(input: OpenKnownTargetInput): Promise<null> {
  return invoke<null>("app_open_known_target", { input });
}

export function appNativeSettingsGet(): Promise<NativeSettings> {
  return invoke<NativeSettings>("app_native_settings_get");
}

export function appNativeSettingsUpdate(
  input: NativeSettingsChange,
): Promise<NativeSettings> {
  return invoke<NativeSettings>("app_native_settings_update", { input });
}

export function appWindowStateReset(): Promise<NativeSettings> {
  return invoke<NativeSettings>("app_window_state_reset");
}

export function appSettingList(
  input: SettingListInput,
): Promise<Array<ParamEntry>> {
  return invoke<Array<ParamEntry>>("app_setting_list", { input });
}

export function appSettingSet(input: SettingSetInput): Promise<ParamEntry> {
  return invoke<ParamEntry>("app_setting_set", { input });
}

export function appSettingReset(input: SettingResetInput): Promise<ParamEntry> {
  return invoke<ParamEntry>("app_setting_reset", { input });
}

export function filesFileList(
  input: FileListInput,
): Promise<Page<FileSummary>> {
  return invoke<Page<FileSummary>>("files_file_list", { input });
}

export function filesFilePurposes(): Promise<FilePurposes> {
  return invoke<FilePurposes>("files_file_purposes");
}

export function filesFilePreview(input: FileId): Promise<FilePreview> {
  return invoke<FilePreview>("files_file_preview", { input });
}

export function filesFileTextPage(
  input: FileTextPageInput,
): Promise<FileTextPage> {
  return invoke<FileTextPage>("files_file_text_page", { input });
}

export function filesFileSaveCopy(input: FileSaveInput): Promise<null> {
  return invoke<null>("files_file_save_copy", { input });
}

export function filesFileAdd(input: FileAddInput): Promise<FileSummary> {
  return invoke<FileSummary>("files_file_add", { input });
}

export function filesFileDelete(input: FileDelete): Promise<null> {
  return invoke<null>("files_file_delete", { input });
}

export function filesFileReclaim(): Promise<ReclaimReport> {
  return invoke<ReclaimReport>("files_file_reclaim");
}

export function appJobMineGet(input: JobId): Promise<JobSnapshot> {
  return invoke<JobSnapshot>("app_job_mine_get", { input });
}

export function appJobMineWatch(
  input: JobId,
  channel: StreamChannel<JobEvent>,
): Promise<null> {
  return invoke<null>("app_job_mine_watch", { input, channel });
}

export function appJobMineCancel(input: JobId): Promise<null> {
  return invoke<null>("app_job_mine_cancel", { input });
}

export function appAboutGet(): Promise<AppAbout> {
  return invoke<AppAbout>("app_about_get");
}

export function appFilePick(input: FilePickInput): Promise<FilePicked | null> {
  return invoke<FilePicked | null>("app_file_pick", { input });
}

export function appFileIngressList(): Promise<FileIngressSnapshot> {
  return invoke<FileIngressSnapshot>("app_file_ingress_list");
}

export function appFileIngressClaim(
  input: FileIngressClaim,
): Promise<FilePicked> {
  return invoke<FilePicked>("app_file_ingress_claim", { input });
}

export function appFileIngressDismiss(
  input: FileIngressDismiss,
): Promise<null> {
  return invoke<null>("app_file_ingress_dismiss", { input });
}

export function appFileRecentOpen(input: FileIngressId): Promise<null> {
  return invoke<null>("app_file_recent_open", { input });
}

export function appUpdateStatus(): Promise<UpdateState> {
  return invoke<UpdateState>("app_update_status");
}

export function appUpdateCheck(): Promise<UpdateState> {
  return invoke<UpdateState>("app_update_check");
}

export function appUpdateDownload(
  input: UpdateDownloadInput,
  channel: StreamChannel<OperationProgress>,
): Promise<UpdateState> {
  return invoke<UpdateState>("app_update_download", { input, channel });
}

export function appUpdateInstall(input: UpdateInstallInput): Promise<null> {
  return invoke<null>("app_update_install", { input });
}

export function appDataStatus(): Promise<DataStatus> {
  return invoke<DataStatus>("app_data_status");
}

export function appBackupExport(
  input: ArchiveOperationInput,
  channel: StreamChannel<OperationProgress>,
): Promise<FileArtifact> {
  return invoke<FileArtifact>("app_backup_export", { input, channel });
}

export function appBackupPrepareRestore(
  input: ArchiveOperationInput,
  channel: StreamChannel<OperationProgress>,
): Promise<RestorePlan> {
  return invoke<RestorePlan>("app_backup_prepare_restore", { input, channel });
}

export function appBackupRestore(
  input: RestoreCommitInput,
): Promise<RestoreAccepted> {
  return invoke<RestoreAccepted>("app_backup_restore", { input });
}

export function appDiagnosticsExport(
  input: DiagnosticExportInput,
): Promise<FileArtifact> {
  return invoke<FileArtifact>("app_diagnostics_export", { input });
}

export function appNetworkSettingsGet(): Promise<NetworkSettings> {
  return invoke<NetworkSettings>("app_network_settings_get");
}

export function appNetworkSettingsUpdate(
  input: NetworkSettingsUpdate,
): Promise<NetworkSettings> {
  return invoke<NetworkSettings>("app_network_settings_update", { input });
}

export function appWorkbenchGet(): Promise<WorkbenchSnapshot> {
  return invoke<WorkbenchSnapshot>("app_workbench_get");
}

export function appKeyboardGet(): Promise<KeyboardSettings> {
  return invoke<KeyboardSettings>("app_keyboard_get");
}

export function appKeyboardUpdate(
  input: KeyboardUpdate,
): Promise<KeyboardSettings> {
  return invoke<KeyboardSettings>("app_keyboard_update", { input });
}

export function appWorkbenchUpdate(
  input: WorkbenchUpdate,
): Promise<WorkbenchSnapshot> {
  return invoke<WorkbenchSnapshot>("app_workbench_update", { input });
}

export function appWorkbenchResetLayout(
  input: WorkbenchResetLayout,
): Promise<WorkbenchSnapshot> {
  return invoke<WorkbenchSnapshot>("app_workbench_reset_layout", { input });
}

export function appSettingsGet(): Promise<AppSettings> {
  return invoke<AppSettings>("app_settings_get");
}

export function appSettingsUpdate(
  input: AppSettingsUpdate,
): Promise<AppSettings> {
  return invoke<AppSettings>("app_settings_update", { input });
}

export function appModulesList(): Promise<AppModules> {
  return invoke<AppModules>("app_modules_list");
}

export function appStreamCancel(input: StreamCancel): Promise<null> {
  return invoke<null>("app_stream_cancel", { input });
}

export function devtoolsJobList(
  input: JobListInput,
): Promise<Page<JobSummary>> {
  return invoke<Page<JobSummary>>("devtools_job_list", { input });
}

export function devtoolsJobGet(input: JobId): Promise<JobDetail> {
  return invoke<JobDetail>("devtools_job_get", { input });
}

export function devtoolsJobWatch(
  input: JobId,
  channel: StreamChannel<JobEvent>,
): Promise<null> {
  return invoke<null>("devtools_job_watch", { input, channel });
}

export function devtoolsJobCancel(input: JobId): Promise<null> {
  return invoke<null>("devtools_job_cancel", { input });
}

export function devtoolsJobRetry(input: JobId): Promise<null> {
  return invoke<null>("devtools_job_retry", { input });
}

export function devtoolsJobResolve(input: JobResolve): Promise<null> {
  return invoke<null>("devtools_job_resolve", { input });
}

export function devtoolsScheduleList(): Promise<Array<ScheduleSnapshot>> {
  return invoke<Array<ScheduleSnapshot>>("devtools_schedule_list");
}

export function devtoolsScheduleRunNow(
  input: ScheduleId,
): Promise<JobSubmitted> {
  return invoke<JobSubmitted>("devtools_schedule_run_now", { input });
}

export function accountUserMe(): Promise<CurrentUser> {
  return invoke<CurrentUser>("account_user_me");
}

export function notifyList(
  input: NotificationListInput,
): Promise<Page<NotificationItem>> {
  return invoke<Page<NotificationItem>>("notify_list", { input });
}

export function notifyUnreadCount(): Promise<number> {
  return invoke<number>("notify_unread_count");
}

export function notifyTestSend(): Promise<NotifyTestResult> {
  return invoke<NotifyTestResult>("notify_test_send");
}

export function notifyMarkRead(input: NotificationReadInput): Promise<null> {
  return invoke<null>("notify_mark_read", { input });
}

export function notifyMarkAllRead(): Promise<null> {
  return invoke<null>("notify_mark_all_read");
}

export function accountUserProfileUpdate(
  input: UserProfileUpdate,
): Promise<null> {
  return invoke<null>("account_user_profile_update", { input });
}

export function accountUserPasswordChange(
  input: UserPasswordChange,
): Promise<null> {
  return invoke<null>("account_user_password_change", { input });
}

export function accountAuthStatus(): Promise<AuthStatus> {
  return invoke<AuthStatus>("account_auth_status");
}

export function accountAuthLogin(input: LoginInput): Promise<null> {
  return invoke<null>("account_auth_login", { input });
}

export function accountAuthCaptcha(): Promise<CaptchaChallenge> {
  return invoke<CaptchaChallenge>("account_auth_captcha");
}

export function accountAuthRecover(
  input: RecoverInput,
): Promise<RecoverResult> {
  return invoke<RecoverResult>("account_auth_recover", { input });
}

export function accountAuthInitialize(
  input: PasswordInput,
): Promise<RecoveryCodes> {
  return invoke<RecoveryCodes>("account_auth_initialize", { input });
}

export function accountAuthConfirmMode(input: PasswordProof): Promise<null> {
  return invoke<null>("account_auth_confirm_mode", { input });
}

export function accountAuthLogout(): Promise<null> {
  return invoke<null>("account_auth_logout");
}

export function accountSessionLock(): Promise<null> {
  return invoke<null>("account_session_lock");
}

export function accountSessionUnlock(input: PasswordProof): Promise<null> {
  return invoke<null>("account_session_unlock", { input });
}

export function accountSessionTouch(): Promise<null> {
  return invoke<null>("account_session_touch");
}

export function accountAuthEnableLogin(
  input: PasswordInput,
): Promise<RecoveryCodes> {
  return invoke<RecoveryCodes>("account_auth_enable_login", { input });
}

export function accountAuthDisableLogin(input: PasswordProof): Promise<null> {
  return invoke<null>("account_auth_disable_login", { input });
}

export function accountAuthRecoveryRegenerate(
  input: PasswordProof,
): Promise<RecoveryCodes> {
  return invoke<RecoveryCodes>("account_auth_recovery_regenerate", { input });
}

export function accountAuthRecoveryRemaining(): Promise<RecoveryRemaining> {
  return invoke<RecoveryRemaining>("account_auth_recovery_remaining");
}

export function serverSessionStatus(): Promise<ServerSessionStatus> {
  return invoke<ServerSessionStatus>("server_session_status");
}

export function serverLogin(input: ServerLoginInput): Promise<ServerSession> {
  return invoke<ServerSession>("server_login", { input });
}

export function serverCaptchaGet(
  input: ServerCaptchaGetInput,
): Promise<ServerCaptcha> {
  return invoke<ServerCaptcha>("server_captcha_get", { input });
}

export function serverCaptchaCheck(
  input: ServerCaptchaCheckInput,
): Promise<string> {
  return invoke<string>("server_captcha_check", { input });
}

export function serverSmsSend(input: ServerSmsSendInput): Promise<number> {
  return invoke<number>("server_sms_send", { input });
}

export function serverSmsLogin(
  input: ServerSmsLoginInput,
): Promise<ServerSession> {
  return invoke<ServerSession>("server_sms_login", { input });
}

export function serverPasswordReset(
  input: ServerPasswordResetInput,
): Promise<null> {
  return invoke<null>("server_password_reset", { input });
}

export function serverLogout(
  input: ServerLogoutInput,
): Promise<ServerLogoutResult> {
  return invoke<ServerLogoutResult>("server_logout", { input });
}

export function profileGet(): Promise<UserProfile> {
  return invoke<UserProfile>("profile_get");
}

export function profileUpdate(
  input: ProfileUpdateInput,
): Promise<ProfileWriteResult> {
  return invoke<ProfileWriteResult>("profile_update", { input });
}

export function profileAvatarUpload(
  input: ProfileAvatarUploadInput,
): Promise<ProfileWriteResult> {
  return invoke<ProfileWriteResult>("profile_avatar_upload", { input });
}

export function profileDeletionSmsSend(
  input: ProfileDeletionSmsSendInput,
): Promise<number> {
  return invoke<number>("profile_deletion_sms_send", { input });
}

export function profileDeletionRequest(
  input: ProfileDeletionRequestInput,
): Promise<null> {
  return invoke<null>("profile_deletion_request", { input });
}

export function profilePasswordPolicy(): Promise<PasswordPolicy | null> {
  return invoke<PasswordPolicy | null>("profile_password_policy");
}

export function profilePasswordSmsSend(
  input: ProfilePasswordSmsSendInput,
): Promise<number> {
  return invoke<number>("profile_password_sms_send", { input });
}

export function profilePasswordUpdate(
  input: ProfilePasswordUpdateInput,
): Promise<null> {
  return invoke<null>("profile_password_update", { input });
}

export function profileLevels(): Promise<Array<ProfileLevelThreshold>> {
  return invoke<Array<ProfileLevelThreshold>>("profile_levels");
}

export function profilePointPage(
  input: ProfilePointPageInput,
): Promise<ProfilePointPage> {
  return invoke<ProfilePointPage>("profile_point_page", { input });
}

export function profileSignInSummary(): Promise<ProfileSignInSummary> {
  return invoke<ProfileSignInSummary>("profile_sign_in_summary");
}

export function profileSignIn(
  input: ProfileSessionInput,
): Promise<ProfileSignInReward> {
  return invoke<ProfileSignInReward>("profile_sign_in", { input });
}

export function profileOnlineDevices(): Promise<Array<OnlineDevice>> {
  return invoke<Array<OnlineDevice>>("profile_online_devices");
}

export function profileKickoutOtherDevices(
  input: ProfileSessionInput,
): Promise<null> {
  return invoke<null>("profile_kickout_other_devices", { input });
}

export function profileKickoutDevice(input: KickoutDeviceInput): Promise<null> {
  return invoke<null>("profile_kickout_device", { input });
}

export function inboxList(input: InboxListInput): Promise<InboxPage> {
  return invoke<InboxPage>("inbox_list", { input });
}

export function inboxGet(input: InboxIdInput): Promise<InboxMessage> {
  return invoke<InboxMessage>("inbox_get", { input });
}

export function inboxUnreadCount(): Promise<number> {
  return invoke<number>("inbox_unread_count");
}

export function inboxMarkRead(input: InboxReadInput): Promise<null> {
  return invoke<null>("inbox_mark_read", { input });
}

export function inboxMarkAllRead(input: InboxMarkAllReadInput): Promise<null> {
  return invoke<null>("inbox_mark_all_read", { input });
}

export function inboxNotifyNew(input: InboxNotifyInput): Promise<boolean> {
  return invoke<boolean>("inbox_notify_new", { input });
}

export function announcementPage(
  input: AnnouncementPageInput,
): Promise<AnnouncementPageResult> {
  return invoke<AnnouncementPageResult>("announcement_page", { input });
}

export function announcementGet(
  input: AnnouncementGetInput,
): Promise<AnnouncementItem> {
  return invoke<AnnouncementItem>("announcement_get", { input });
}

export function customerserviceWatch(
  input: ChatWatchInput,
  channel: StreamChannel<ChatHint>,
): Promise<null> {
  return invoke<null>("customerservice_watch", { input, channel });
}

export function customerserviceCurrent(
  input: ChatScope,
): Promise<ChatCurrent | null> {
  return invoke<ChatCurrent | null>("customerservice_current", { input });
}

export function customerserviceHistory(
  input: ChatHistoryInput,
): Promise<ChatHistory> {
  return invoke<ChatHistory>("customerservice_history", { input });
}

export function customerserviceSend(
  input: ChatSendInput,
): Promise<ChatReceipt> {
  return invoke<ChatReceipt>("customerservice_send", { input });
}

export function customerserviceResult(
  input: ChatResultInput,
): Promise<ChatReceipt | null> {
  return invoke<ChatReceipt | null>("customerservice_result", { input });
}

export function payOrderPage(input: PayPageInput): Promise<PayPageResult> {
  return invoke<PayPageResult>("pay_order_page", { input });
}

export function payOrderGet(input: PayGetInput): Promise<PayOrder> {
  return invoke<PayOrder>("pay_order_get", { input });
}

export function payOrderSubmit(
  input: PaySubmitInput,
): Promise<PaySubmitResult> {
  return invoke<PaySubmitResult>("pay_order_submit", { input });
}

export function payOrderSync(input: PayVersionInput): Promise<PayOrder> {
  return invoke<PayOrder>("pay_order_sync", { input });
}

export function payOrderClose(input: PayVersionInput): Promise<PayOrder> {
  return invoke<PayOrder>("pay_order_close", { input });
}

export function tradeProductPage(
  input: TradePageInput,
): Promise<TradeProductPage> {
  return invoke<TradeProductPage>("trade_product_page", { input });
}

export function tradeProductGet(
  input: TradeGetInput,
): Promise<TradeProductDetail> {
  return invoke<TradeProductDetail>("trade_product_get", { input });
}

export function tradeOrderPage(
  input: TradeOrderPageInput,
): Promise<TradeOrderPage> {
  return invoke<TradeOrderPage>("trade_order_page", { input });
}

export function tradeOrderGet(input: TradeGetInput): Promise<TradeOrderDetail> {
  return invoke<TradeOrderDetail>("trade_order_get", { input });
}

export function tradeOrderCreate(
  input: TradeCreateInput,
): Promise<TradeCreated> {
  return invoke<TradeCreated>("trade_order_create", { input });
}

export function tradeOrderCancel(
  input: TradeCancelInput,
): Promise<TradeOrderDetail> {
  return invoke<TradeOrderDetail>("trade_order_cancel", { input });
}

export function tradeOrderReceive(
  input: TradeReceiveInput,
): Promise<TradeOrderDetail> {
  return invoke<TradeOrderDetail>("trade_order_receive", { input });
}

export function tradeRefundApply(
  input: TradeRefundInput,
): Promise<TradeApplied> {
  return invoke<TradeApplied>("trade_refund_apply", { input });
}
