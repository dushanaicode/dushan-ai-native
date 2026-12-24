use super::{AppState, ChatReceipt, ChatResultInput};
use deskbase_framework::{error::IpcError, ipc};

#[tauri::command]
pub async fn customerservice_result(
    state: tauri::State<'_, AppState>,
    input: ChatResultInput,
) -> Result<Option<ChatReceipt>, IpcError> {
    ipc::execute(
        state.inner(),
        stringify!(customerservice_result),
        |state| async move { state.customer.chat_result(&state.execution, input).await },
    )
    .await
}
