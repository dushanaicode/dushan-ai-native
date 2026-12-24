use super::{AppState, TradeCreateInput, TradeCreated};
use deskbase_framework::{error::IpcError, ipc};

#[tauri::command]
pub async fn trade_order_create(
    state: tauri::State<'_, AppState>,
    input: TradeCreateInput,
) -> Result<TradeCreated, IpcError> {
    ipc::execute(
        state.inner(),
        stringify!(trade_order_create),
        |state| async move { state.trade.order_create(input).await },
    )
    .await
}
