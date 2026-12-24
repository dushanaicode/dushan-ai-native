use super::{AppState, ServerSmsSendInput};
use deskbase_framework::{error::IpcError, ipc};

#[tauri::command]
pub async fn server_sms_send(
    state: tauri::State<'_, AppState>,
    input: ServerSmsSendInput,
) -> Result<u32, IpcError> {
    ipc::execute(
        state.inner(),
        stringify!(server_sms_send),
        |state| async move { state.server.sms_send(&state.execution, input).await },
    )
    .await
}
