use super::{AnnouncementGetInput, AnnouncementItem, AppState};
use deskbase_framework::{error::IpcError, ipc};

#[tauri::command]
pub async fn announcement_get(
    state: tauri::State<'_, AppState>,
    input: AnnouncementGetInput,
) -> Result<AnnouncementItem, IpcError> {
    ipc::execute(
        state.inner(),
        stringify!(announcement_get),
        |state| async move { state.announcement.get(input).await },
    )
    .await
}
