use super::{AppState, KickoutDeviceInput};
use deskbase_framework::{error::IpcError, ipc};

#[tauri::command]
pub async fn profile_kickout_device(
    state: tauri::State<'_, AppState>,
    input: KickoutDeviceInput,
) -> Result<(), IpcError> {
    ipc::execute(
        state.inner(),
        stringify!(profile_kickout_device),
        |state| async move { state.profile.kickout_device(&state.execution, input).await },
    )
    .await
}
