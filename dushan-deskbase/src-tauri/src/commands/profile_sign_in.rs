use super::{AppState, ProfileSessionInput, ProfileSignInReward};
use deskbase_framework::{error::IpcError, ipc};

#[tauri::command]
pub async fn profile_sign_in(
    state: tauri::State<'_, AppState>,
    input: ProfileSessionInput,
) -> Result<ProfileSignInReward, IpcError> {
    ipc::execute(
        state.inner(),
        stringify!(profile_sign_in),
        |state| async move { state.profile.sign_in(input).await },
    )
    .await
}
