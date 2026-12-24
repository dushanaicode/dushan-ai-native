use super::{AppState, ServerSessionStatus};
use deskbase_framework::{error::IpcError, ipc};

#[tauri::command]
pub async fn server_session_status(
    state: tauri::State<'_, AppState>,
) -> Result<ServerSessionStatus, IpcError> {
    ipc::execute(
        state.inner(),
        stringify!(server_session_status),
        |state| async move { state.server.session_status(&state.execution).await },
    )
    .await
}
