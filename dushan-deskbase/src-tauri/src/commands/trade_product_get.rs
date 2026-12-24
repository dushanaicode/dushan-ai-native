use super::{AppState, TradeGetInput, TradeProductDetail};
use deskbase_framework::{error::IpcError, ipc};

#[tauri::command]
pub async fn trade_product_get(
    state: tauri::State<'_, AppState>,
    input: TradeGetInput,
) -> Result<TradeProductDetail, IpcError> {
    ipc::execute(
        state.inner(),
        stringify!(trade_product_get),
        |state| async move { state.trade.product_get(input).await },
    )
    .await
}
