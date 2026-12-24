use super::{AppState, ServerCaptcha, ServerCaptchaGetInput};
use deskbase_framework::{error::IpcError, ipc};

#[tauri::command]
pub async fn server_captcha_get(
    state: tauri::State<'_, AppState>,
    input: ServerCaptchaGetInput,
) -> Result<ServerCaptcha, IpcError> {
    ipc::execute(
        state.inner(),
        stringify!(server_captcha_get),
        |state| async move { state.server.captcha_get(&state.execution, input).await },
    )
    .await
}
