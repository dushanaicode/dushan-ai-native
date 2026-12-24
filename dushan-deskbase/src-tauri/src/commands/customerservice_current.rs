use super::{AppState, ChatCurrent, ChatScope};
use deskbase_framework::{error::IpcError, ipc};

#[tauri::command]
pub async fn customerservice_current(
    state: tauri::State<'_, AppState>,
    input: ChatScope,
) -> Result<Option<ChatCurrent>, IpcError> {
    ipc::execute(
        state.inner(),
        stringify!(customerservice_current),
        |state| async move { state.customer.chat_current(&state.execution, input).await },
    )
    .await
}
