use super::{AppState, ProfileSessionInput};
use deskbase_framework::{error::IpcError, ipc};

#[tauri::command]
pub async fn profile_kickout_other_devices(
    state: tauri::State<'_, AppState>,
    input: ProfileSessionInput,
) -> Result<(), IpcError> {
    ipc::execute(
        state.inner(),
        stringify!(profile_kickout_other_devices),
        |state| async move { state.profile.kickout_other_devices(input).await },
    )
    .await
}
