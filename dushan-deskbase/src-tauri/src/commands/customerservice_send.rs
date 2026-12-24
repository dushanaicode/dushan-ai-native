use super::{AppState, ChatReceipt, ChatSendInput};
use deskbase_framework::{error::IpcError, ipc};

#[tauri::command]
pub async fn customerservice_send(
    state: tauri::State<'_, AppState>,
    input: ChatSendInput,
) -> Result<ChatReceipt, IpcError> {
    ipc::execute(
        state.inner(),
        stringify!(customerservice_send),
        |state| async move { state.customer.chat_send(&state.execution, input).await },
    )
    .await
}
