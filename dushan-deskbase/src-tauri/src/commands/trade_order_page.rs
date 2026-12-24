use super::{AppState, TradeOrderPage, TradeOrderPageInput};
use deskbase_framework::{error::IpcError, ipc};

#[tauri::command]
pub async fn trade_order_page(
    state: tauri::State<'_, AppState>,
    input: TradeOrderPageInput,
) -> Result<TradeOrderPage, IpcError> {
    ipc::execute(
        state.inner(),
        stringify!(trade_order_page),
        |state| async move { state.trade.order_page(input).await },
    )
    .await
}
