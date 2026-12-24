use super::{AppState, ProfileLevelThreshold};
use deskbase_framework::{error::IpcError, ipc};

#[tauri::command]
pub async fn profile_levels(
    state: tauri::State<'_, AppState>,
) -> Result<Vec<ProfileLevelThreshold>, IpcError> {
    ipc::execute(
        state.inner(),
        stringify!(profile_levels),
        |state| async move { state.profile.levels().await },
    )
    .await
}
