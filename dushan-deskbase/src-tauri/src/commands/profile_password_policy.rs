use super::{AppState, PasswordPolicy};
use deskbase_framework::{error::IpcError, ipc};

#[tauri::command]
pub async fn profile_password_policy(
    state: tauri::State<'_, AppState>,
) -> Result<Option<PasswordPolicy>, IpcError> {
    ipc::execute(
        state.inner(),
        stringify!(profile_password_policy),
        |state| async move { state.profile.password_policy(&state.execution).await },
    )
    .await
}
