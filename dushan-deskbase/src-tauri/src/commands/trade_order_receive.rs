use super::{AppState, TradeOrderDetail, TradeReceiveInput};
use deskbase_framework::{error::IpcError, ipc};

#[tauri::command]
pub async fn trade_order_receive(
    state: tauri::State<'_, AppState>,
    input: TradeReceiveInput,
) -> Result<TradeOrderDetail, IpcError> {
    ipc::execute(
        state.inner(),
        stringify!(trade_order_receive),
        |state| async move { state.trade.order_receive(input).await },
    )
    .await
}
