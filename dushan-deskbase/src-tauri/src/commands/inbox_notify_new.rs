use super::{AppState, InboxNotifyInput};
use deskbase_framework::{error::IpcError, ipc};

#[tauri::command]
pub async fn inbox_notify_new(
    state: tauri::State<'_, AppState>,
    input: InboxNotifyInput,
) -> Result<bool, IpcError> {
    ipc::execute(
        state.inner(),
        stringify!(inbox_notify_new),
        |state| async move { state.inbox.notify_new(&state.execution, input).await },
    )
    .await
}
