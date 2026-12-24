use super::{AnnouncementPageInput, AnnouncementPageResult, AppState};
use deskbase_framework::{error::IpcError, ipc};

#[tauri::command]
pub async fn announcement_page(
    state: tauri::State<'_, AppState>,
    input: AnnouncementPageInput,
) -> Result<AnnouncementPageResult, IpcError> {
    ipc::execute(
        state.inner(),
        stringify!(announcement_page),
        |state| async move { state.announcement.page(input).await },
    )
    .await
}
