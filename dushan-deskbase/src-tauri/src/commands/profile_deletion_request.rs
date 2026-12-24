use super::{AppState, ProfileDeletionRequestInput};
use deskbase_framework::{error::IpcError, ipc};

#[tauri::command]
pub async fn profile_deletion_request(
    state: tauri::State<'_, AppState>,
    input: ProfileDeletionRequestInput,
) -> Result<(), IpcError> {
    ipc::execute(
        state.inner(),
        stringify!(profile_deletion_request),
        |state| async move {
            state
                .profile
                .request_deletion(&state.execution, input)
                .await
        },
    )
    .await
}
