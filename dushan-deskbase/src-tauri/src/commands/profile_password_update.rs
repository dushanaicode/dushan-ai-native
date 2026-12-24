use super::{AppState, ProfilePasswordUpdateInput};
use deskbase_framework::{error::IpcError, ipc};

#[tauri::command]
pub async fn profile_password_update(
    state: tauri::State<'_, AppState>,
    input: ProfilePasswordUpdateInput,
) -> Result<(), IpcError> {
    ipc::execute(
        state.inner(),
        stringify!(profile_password_update),
        |state| async move { state.profile.update_password(&state.execution, input).await },
    )
    .await
}
