use super::{AppState, OnlineDevice};
use deskbase_framework::{error::IpcError, ipc};

#[tauri::command]
pub async fn profile_online_devices(
    state: tauri::State<'_, AppState>,
) -> Result<Vec<OnlineDevice>, IpcError> {
    ipc::execute(
        state.inner(),
        stringify!(profile_online_devices),
        |state| async move { state.profile.online_devices(&state.execution).await },
    )
    .await
}
