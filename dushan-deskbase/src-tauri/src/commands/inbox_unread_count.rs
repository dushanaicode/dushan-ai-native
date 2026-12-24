use super::AppState;
use deskbase_framework::{error::IpcError, ipc};

#[tauri::command]
pub async fn inbox_unread_count(state: tauri::State<'_, AppState>) -> Result<u32, IpcError> {
    ipc::execute(
        state.inner(),
        stringify!(inbox_unread_count),
        |state| async move { state.inbox.unread_count(&state.execution).await },
    )
    .await
}
