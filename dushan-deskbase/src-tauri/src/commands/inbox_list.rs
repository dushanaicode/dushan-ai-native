use super::{AppState, InboxListInput, InboxPage};
use deskbase_framework::{error::IpcError, ipc};

#[tauri::command]
pub async fn inbox_list(
    state: tauri::State<'_, AppState>,
    input: InboxListInput,
) -> Result<InboxPage, IpcError> {
    ipc::execute(state.inner(), stringify!(inbox_list), |state| async move {
        state.inbox.list(&state.execution, input).await
    })
    .await
}
