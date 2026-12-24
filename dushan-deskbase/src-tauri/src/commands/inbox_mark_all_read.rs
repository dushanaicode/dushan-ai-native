use super::{AppState, InboxMarkAllReadInput};
use deskbase_framework::{error::IpcError, ipc};

#[tauri::command]
pub async fn inbox_mark_all_read(
    state: tauri::State<'_, AppState>,
    input: InboxMarkAllReadInput,
) -> Result<(), IpcError> {
    ipc::execute(
        state.inner(),
        stringify!(inbox_mark_all_read),
        |state| async move { state.inbox.mark_all_read(&state.execution, input).await },
    )
    .await
}
