use super::{AppState, PayGetInput, PayOrder};
use deskbase_framework::{error::IpcError, ipc};

#[tauri::command]
pub async fn pay_order_get(
    state: tauri::State<'_, AppState>,
    input: PayGetInput,
) -> Result<PayOrder, IpcError> {
    ipc::execute(
        state.inner(),
        stringify!(pay_order_get),
        |state| async move { state.pay.get(input).await },
    )
    .await
}
