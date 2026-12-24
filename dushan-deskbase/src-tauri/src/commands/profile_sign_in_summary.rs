use super::{AppState, ProfileSignInSummary};
use deskbase_framework::{error::IpcError, ipc};

#[tauri::command]
pub async fn profile_sign_in_summary(
    state: tauri::State<'_, AppState>,
) -> Result<ProfileSignInSummary, IpcError> {
    ipc::execute(
        state.inner(),
        stringify!(profile_sign_in_summary),
        |state| async move { state.profile.sign_in_summary().await },
    )
    .await
}
