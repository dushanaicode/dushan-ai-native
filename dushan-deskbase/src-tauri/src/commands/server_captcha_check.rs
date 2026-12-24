use super::{AppState, ServerCaptchaCheckInput};
use deskbase_framework::{error::IpcError, ipc};

#[tauri::command]
pub async fn server_captcha_check(
    state: tauri::State<'_, AppState>,
    input: ServerCaptchaCheckInput,
) -> Result<String, IpcError> {
    ipc::execute(
        state.inner(),
        stringify!(server_captcha_check),
        |state| async move { state.server.captcha_check(&state.execution, input).await },
    )
    .await
}
