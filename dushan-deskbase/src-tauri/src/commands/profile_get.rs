use super::{AppState, UserProfile};
use deskbase_framework::{error::IpcError, ipc};

#[tauri::command]
pub async fn profile_get(state: tauri::State<'_, AppState>) -> Result<UserProfile, IpcError> {
    ipc::execute(state.inner(), stringify!(profile_get), |state| async move {
        state.profile.get(&state.execution).await
    })
    .await
}
