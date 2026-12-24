use super::{AppState, TradePageInput, TradeProductPage};
use deskbase_framework::{error::IpcError, ipc};

#[tauri::command]
pub async fn trade_product_page(
    state: tauri::State<'_, AppState>,
    input: TradePageInput,
) -> Result<TradeProductPage, IpcError> {
    ipc::execute(
        state.inner(),
        stringify!(trade_product_page),
        |state| async move { state.trade.product_page(input).await },
    )
    .await
}
