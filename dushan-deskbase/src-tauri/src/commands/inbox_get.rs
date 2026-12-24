use super::{AppState, InboxIdInput, InboxMessage};
use deskbase_framework::{error::IpcError, ipc};

#[tauri::command]
pub async fn inbox_get(
    state: tauri::State<'_, AppState>,
    input: InboxIdInput,
) -> Result<InboxMessage, IpcError> {
    ipc::execute(state.inner(), stringify!(inbox_get), |state| async move {
        state.inbox.get(&state.execution, input).await
    })
    .await
}
