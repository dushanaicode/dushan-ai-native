use super::{AppState, ChatHistory, ChatHistoryInput};
use deskbase_framework::{error::IpcError, ipc};

#[tauri::command]
pub async fn customerservice_history(
    state: tauri::State<'_, AppState>,
    input: ChatHistoryInput,
) -> Result<ChatHistory, IpcError> {
    ipc::execute(
        state.inner(),
        stringify!(customerservice_history),
        |state| async move { state.customer.chat_history(&state.execution, input).await },
    )
    .await
}
