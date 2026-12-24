use super::{AppState, TradeCancelInput, TradeOrderDetail};
use deskbase_framework::{error::IpcError, ipc};

#[tauri::command]
pub async fn trade_order_cancel(
    state: tauri::State<'_, AppState>,
    input: TradeCancelInput,
) -> Result<TradeOrderDetail, IpcError> {
    ipc::execute(
        state.inner(),
        stringify!(trade_order_cancel),
        |state| async move { state.trade.order_cancel(input).await },
    )
    .await
}
