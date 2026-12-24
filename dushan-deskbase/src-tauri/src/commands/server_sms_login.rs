use super::{AppState, ServerSession, ServerSmsLoginInput};
use deskbase_framework::{error::IpcError, ipc};

#[tauri::command]
pub async fn server_sms_login(
    state: tauri::State<'_, AppState>,
    input: ServerSmsLoginInput,
) -> Result<ServerSession, IpcError> {
    ipc::execute(
        state.inner(),
        stringify!(server_sms_login),
        |state| async move { state.server.sms_login(&state.execution, input).await },
    )
    .await
}
