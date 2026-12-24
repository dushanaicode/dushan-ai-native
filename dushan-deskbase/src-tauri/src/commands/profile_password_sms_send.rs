use super::{AppState, ProfilePasswordSmsSendInput};
use deskbase_framework::{error::IpcError, ipc};

#[tauri::command]
pub async fn profile_password_sms_send(
    state: tauri::State<'_, AppState>,
    input: ProfilePasswordSmsSendInput,
) -> Result<u32, IpcError> {
    ipc::execute(
        state.inner(),
        stringify!(profile_password_sms_send),
        |state| async move {
            state
                .profile
                .send_password_sms_code(&state.execution, input)
                .await
        },
    )
    .await
}
