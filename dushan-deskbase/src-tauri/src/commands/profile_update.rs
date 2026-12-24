use super::{AppState, ProfileUpdateInput, ProfileWriteResult};
use deskbase_framework::{error::IpcError, ipc};

#[tauri::command]
pub async fn profile_update(
    state: tauri::State<'_, AppState>,
    input: ProfileUpdateInput,
) -> Result<ProfileWriteResult, IpcError> {
    ipc::execute(
        state.inner(),
        stringify!(profile_update),
        |state| async move { state.profile.update(&state.execution, input).await },
    )
    .await
}
