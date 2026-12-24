use super::{AppState, PayPageInput, PayPageResult};
use deskbase_framework::{error::IpcError, ipc};

#[tauri::command]
pub async fn pay_order_page(
    state: tauri::State<'_, AppState>,
    input: PayPageInput,
) -> Result<PayPageResult, IpcError> {
    ipc::execute(
        state.inner(),
        stringify!(pay_order_page),
        |state| async move { state.pay.page(input).await },
    )
    .await
}
