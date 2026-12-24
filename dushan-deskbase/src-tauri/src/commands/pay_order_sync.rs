use super::{AppState, PayOrder, PayVersionInput};
use deskbase_framework::{error::IpcError, ipc};

#[tauri::command]
pub async fn pay_order_sync(
    state: tauri::State<'_, AppState>,
    input: PayVersionInput,
) -> Result<PayOrder, IpcError> {
    ipc::execute(
        state.inner(),
        stringify!(pay_order_sync),
        |state| async move { state.pay.sync(input).await },
    )
    .await
}
