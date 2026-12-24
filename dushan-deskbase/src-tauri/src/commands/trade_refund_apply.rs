use super::{AppState, TradeApplied, TradeRefundInput};
use deskbase_framework::{error::IpcError, ipc};

#[tauri::command]
pub async fn trade_refund_apply(
    state: tauri::State<'_, AppState>,
    input: TradeRefundInput,
) -> Result<TradeApplied, IpcError> {
    ipc::execute(
        state.inner(),
        stringify!(trade_refund_apply),
        |state| async move { state.trade.refund_apply(input).await },
    )
    .await
}
