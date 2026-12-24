use super::{AppState, ServerLogoutInput, ServerLogoutResult};
use deskbase_framework::{error::IpcError, ipc};

#[tauri::command]
pub async fn server_logout(
    state: tauri::State<'_, AppState>,
    input: ServerLogoutInput,
) -> Result<ServerLogoutResult, IpcError> {
    ipc::execute(
        state.inner(),
        stringify!(server_logout),
        |state| async move { state.server.logout(&state.execution, input).await },
    )
    .await
}
