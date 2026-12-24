use super::{AppState, JobId};
use deskbase_framework::{error::IpcError, ipc};
#[tauri::command]
pub async fn app_job_mine_cancel(
    state: tauri::State<'_, AppState>,
    input: JobId,
) -> Result<(), IpcError> {
    ipc::execute(
        state.inner(),
        stringify!(app_job_mine_cancel),
        |state| async move {
            deskbase_framework::job::cancel_mine(&state.jobs, state.execution.actor, input.id).await
        },
    )
    .await
}
