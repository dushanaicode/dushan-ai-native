use super::{AppState, ChatHint, ChatWatchInput};
use crate::stream::ChannelSink;
use deskbase_framework::{
    actor::Actor,
    error::{AppError, IpcError},
    ipc,
    stream::{StreamEvent, StreamOwner},
};
use deskbase_module_account::AUTH_REQUIRED;

#[tauri::command]
pub async fn customerservice_watch<R: tauri::Runtime>(
    window: tauri::WebviewWindow<R>,
    state: tauri::State<'_, AppState>,
    input: ChatWatchInput,
    channel: tauri::ipc::Channel<StreamEvent<ChatHint>>,
) -> Result<(), IpcError> {
    ipc::execute(
        state.inner(),
        stringify!(customerservice_watch),
        |state| async move {
            let actor = state.execution.actor;
            let Actor::User(user) = actor else {
                return Err(AppError::new(AUTH_REQUIRED));
            };
            let customer = state.customer.clone();
            let account = state.account.clone();
            let (id, stream) = account
                .with_active_user(user, || {
                    let stream = state.streams.open(
                        StreamOwner {
                            actor,
                            scope: window.label().into(),
                        },
                        ChannelSink(channel),
                    )?;
                    let id = customer.bind_chat(user, input, &stream)?;
                    Ok((id, stream))
                })
                .await?
                .ok_or_else(|| AppError::new(AUTH_REQUIRED))?;
            tauri::async_runtime::spawn(async move {
                let active = |hint: Option<ChatHint>| {
                    let stream = &stream;
                    let account = &account;
                    async move {
                        account
                            .with_active_user(user, move || match hint {
                                Some(data) => stream.delta(data),
                                None => Ok(()),
                            })
                            .await?
                            .ok_or_else(|| AppError::new(AUTH_REQUIRED))
                    }
                };
                let result = tokio::select! {
                    result = customer.watch_chat(id, &stream, |data| active(Some(data))) => result,
                    result = async {
                        loop {
                            tokio::time::sleep(std::time::Duration::from_secs(1)).await;
                            active(None).await?;
                        }
                    } => result,
                };
                let terminal = match result {
                    Ok(()) => stream.cancelled(),
                    Err(error) => stream.failed(error.code().as_str().into(), Default::default()),
                };
                if let Err(error) = terminal {
                    tracing::warn!(code = %error.code(), "客服窗口订阅已关闭");
                }
            });
            Ok(())
        },
    )
    .await
}
