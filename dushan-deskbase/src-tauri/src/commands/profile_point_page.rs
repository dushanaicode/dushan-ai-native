use super::{AppState, ProfilePointPage, ProfilePointPageInput};
use deskbase_framework::{error::IpcError, ipc};

#[tauri::command]
pub async fn profile_point_page(
    state: tauri::State<'_, AppState>,
    input: ProfilePointPageInput,
) -> Result<ProfilePointPage, IpcError> {
    ipc::execute(
        state.inner(),
        stringify!(profile_point_page),
        |state| async move { state.profile.point_page(input).await },
    )
    .await
}
