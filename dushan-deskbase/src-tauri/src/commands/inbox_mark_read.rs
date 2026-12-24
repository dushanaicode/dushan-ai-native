use super::{AppState, InboxReadInput};
use deskbase_framework::{error::IpcError, ipc};

#[tauri::command]
pub async fn inbox_mark_read(
    state: tauri::State<'_, AppState>,
    input: InboxReadInput,
) -> Result<(), IpcError> {
    ipc::execute(
        state.inner(),
        stringify!(inbox_mark_read),
        |state| async move { state.inbox.mark_read(&state.execution, input).await },
    )
    .await
}
