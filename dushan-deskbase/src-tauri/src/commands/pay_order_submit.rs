use super::{AppState, PaySubmitInput, PaySubmitResult};
use deskbase_framework::{error::IpcError, ipc};
use tauri_plugin_opener::OpenerExt;

#[tauri::command]
pub async fn pay_order_submit<R: tauri::Runtime>(
    app: tauri::AppHandle<R>,
    state: tauri::State<'_, AppState>,
    input: PaySubmitInput,
) -> Result<PaySubmitResult, IpcError> {
    ipc::execute(
        state.inner(),
        stringify!(pay_order_submit),
        |state| async move {
            state
                .pay
                .submit(input, |url| {
                    app.opener().open_url(url, None::<&str>).is_ok()
                })
                .await
        },
    )
    .await
}
