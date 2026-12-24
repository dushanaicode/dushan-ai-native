use super::*;
use deskbase_framework::{
    error::{AppError, IpcError},
    ipc,
};

#[tauri::command]
pub async fn app_keyboard_update(
    state: tauri::State<'_, AppState>,
    input: KeyboardUpdate,
) -> Result<KeyboardSettings, IpcError> {
    ipc::execute(
        state.inner(),
        stringify!(app_keyboard_update),
        |state| async move {
            let actor = state.execution.actor;
            let deskbase_framework::actor::Actor::User(subject) = actor else {
                return Err(AppError::new(deskbase_framework::error::PERMISSION_DENIED));
            };
            let can_edit = subject == state.account.owner_id()?;
            state.require_owner(actor)?;
            state
                .account
                .with_active_user(subject, || {
                    Ok(KeyboardSettings {
                        can_edit,
                        snapshot: state.keyboard.write(subject, input)?,
                    })
                })
                .await?
                .ok_or_else(|| AppError::new(deskbase_framework::error::PERMISSION_DENIED))
        },
    )
    .await
}
