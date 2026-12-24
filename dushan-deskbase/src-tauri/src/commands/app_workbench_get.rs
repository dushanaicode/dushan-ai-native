use super::*;
use deskbase_framework::{
    error::{AppError, IpcError},
    ipc,
};

#[tauri::command]
pub async fn app_workbench_get(
    state: tauri::State<'_, AppState>,
) -> Result<WorkbenchSnapshot, IpcError> {
    ipc::execute(
        state.inner(),
        stringify!(app_workbench_get),
        |state| async move {
            let deskbase_framework::actor::Actor::User(subject) = state.execution.actor else {
                return Err(AppError::new(deskbase_framework::error::PERMISSION_DENIED));
            };
            state
                .account
                .with_active_user(subject, || state.workbench.get(subject))
                .await?
                .ok_or_else(|| AppError::new(deskbase_framework::error::PERMISSION_DENIED))
        },
    )
    .await
}
