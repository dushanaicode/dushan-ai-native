use super::{AppState, PayOrder, PayVersionInput};
use deskbase_framework::{error::IpcError, ipc};

#[tauri::command]
pub async fn pay_order_close(
    state: tauri::State<'_, AppState>,
    input: PayVersionInput,
) -> Result<PayOrder, IpcError> {
    ipc::execute(
        state.inner(),
        stringify!(pay_order_close),
        |state| async move { state.pay.close(input).await },
    )
    .await
}
