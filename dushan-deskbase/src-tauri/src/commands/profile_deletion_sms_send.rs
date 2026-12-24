use super::{AppState, ProfileDeletionSmsSendInput};
use deskbase_framework::{error::IpcError, ipc};

#[tauri::command]
pub async fn profile_deletion_sms_send(
    state: tauri::State<'_, AppState>,
    input: ProfileDeletionSmsSendInput,
) -> Result<u32, IpcError> {
    ipc::execute(
        state.inner(),
        stringify!(profile_deletion_sms_send),
        |state| async move {
            state
                .profile
                .send_deletion_sms_code(&state.execution, input)
                .await
        },
    )
    .await
}
