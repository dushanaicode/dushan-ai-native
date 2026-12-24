use super::{AppState, ServerPasswordResetInput};
use deskbase_framework::{error::IpcError, ipc};

#[tauri::command]
pub async fn server_password_reset(
    state: tauri::State<'_, AppState>,
    input: ServerPasswordResetInput,
) -> Result<(), IpcError> {
    ipc::execute(
        state.inner(),
        stringify!(server_password_reset),
        |state| async move { state.server.password_reset(&state.execution, input).await },
    )
    .await
}
