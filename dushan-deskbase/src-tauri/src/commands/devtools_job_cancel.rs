use super::{AppState, JobId};
use deskbase_framework::{error::IpcError, ipc};

#[tauri::command]
pub async fn devtools_job_cancel(
    state: tauri::State<'_, AppState>,
    input: JobId,
) -> Result<(), IpcError> {
    ipc::execute(
        state.inner(),
        stringify!(devtools_job_cancel),
        |state| async move { deskbase_module_devtools::cancel(&state.jobs, input.id).await },
    )
    .await
}
