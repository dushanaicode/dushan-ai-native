use super::{AppState, ServerLoginInput, ServerSession};
use deskbase_framework::{error::IpcError, ipc};

#[tauri::command]
pub async fn server_login(
    state: tauri::State<'_, AppState>,
    input: ServerLoginInput,
) -> Result<ServerSession, IpcError> {
    ipc::execute(
        state.inner(),
        stringify!(server_login),
        |state| async move { state.server.login(&state.execution, input).await },
    )
    .await
}
