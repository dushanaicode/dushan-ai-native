use super::{AppState, TradeGetInput, TradeOrderDetail};
use deskbase_framework::{error::IpcError, ipc};

#[tauri::command]
pub async fn trade_order_get(
    state: tauri::State<'_, AppState>,
    input: TradeGetInput,
) -> Result<TradeOrderDetail, IpcError> {
    ipc::execute(
        state.inner(),
        stringify!(trade_order_get),
        |state| async move { state.trade.order_get(input).await },
    )
    .await
}
