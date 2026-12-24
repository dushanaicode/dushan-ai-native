use super::{AppState, FileAddInput, FileSummary};
use deskbase_framework::{error::IpcError, ipc};

#[tauri::command]
pub async fn files_file_add(
    state: tauri::State<'_, AppState>,
    input: FileAddInput,
) -> Result<FileSummary, IpcError> {
    ipc::execute(
        state.inner(),
        stringify!(files_file_add),
        |state| async move {
            deskbase_module_files::file::validate_owned_purpose(&input.purpose)?;
            let selected = state.picked_files.take(
                &input.file_token,
                state.execution.actor,
                deskbase_desktop::picked_files::FilePurpose::Store,
                None,
            )?;
            deskbase_module_files::file::add(
                &state.files,
                &state.execution,
                &input.purpose,
                &selected.path,
            )
            .await
        },
    )
    .await
}

#[cfg(test)]
mod tests {
    use super::AppState;
    use crate::{boot, lifecycle::Lifecycle};
    use deskbase_desktop::picked_files::FilePurpose;
    use deskbase_framework::actor::Actor;
    use serde_json::{Value, json};
    use std::{fs, sync::Arc};
    use tauri::{
        Manager, WebviewUrl,
        ipc::{CallbackFn, InvokeBody},
        test::{INVOKE_KEY, get_ipc_response},
        webview::InvokeRequest,
    };

    #[test]
    fn foreign_purpose_is_rejected_before_consuming_picked_file_token() {
        if !boot::tests::child(
            "commands::files_file_add::tests::foreign_purpose_is_rejected_before_consuming_picked_file_token",
        ) {
            return;
        }
        let root = boot::tests::root();
        fs::write(
            root.path().join("config.toml"),
            "[ui]\ndeveloper_mode=true\n",
        )
        .unwrap();
        let app = boot::tests::app();
        let lifecycle = Arc::new(Lifecycle::new());
        let options = boot::Options {
            state_root: Some(root.path().into()),
            ..Default::default()
        };
        let running = tauri::async_runtime::block_on(boot::initialize(
            app.handle(),
            options,
            &lifecycle,
            boot::tests::ports(),
        ))
        .unwrap();
        let shutdown = running.shutdown;
        lifecycle.install(shutdown.clone()).unwrap();
        app.manage(lifecycle.clone());
        app.manage(running.state);
        let window =
            tauri::WebviewWindowBuilder::new(&app, "main", WebviewUrl::App("index.html".into()))
                .data_directory(root.path().join("webview"))
                .build()
                .unwrap();

        let state = window.state::<AppState>();
        let actor = Actor::User(state.account.owner_id().unwrap());
        let source = root.path().join("owned-retry.txt");
        fs::write(&source, "preserve-token-on-foreign-purpose").unwrap();
        let token = state
            .picked_files
            .insert(actor, FilePurpose::Store, source, &["txt".into()])
            .unwrap()
            .token;

        let invoke_add = |purpose: &str| -> Result<Value, Value> {
            get_ipc_response(
                &window,
                InvokeRequest {
                    cmd: "files_file_add".into(),
                    callback: CallbackFn(0),
                    error: CallbackFn(1),
                    url: window.url().unwrap(),
                    body: InvokeBody::Json(json!({
                        "input": { "purpose": purpose, "fileToken": token }
                    })),
                    headers: Default::default(),
                    invoke_key: INVOKE_KEY.into(),
                },
            )
            .map(|response| response.deserialize().unwrap())
        };

        let rejected = invoke_add("demo.attachment").unwrap_err();
        assert_eq!(rejected["code"], "app.input.invalid");
        assert_eq!(rejected["params"]["path"], "purpose");

        // 非自有用途被拒后令牌未被消耗，随后用自有用途提交应一次成功。
        let added = invoke_add("files.attachment").unwrap();
        assert_eq!(added["purpose"], "files.attachment");
        assert_eq!(added["originalName"], "owned-retry.txt");

        tauri::async_runtime::block_on(shutdown.shutdown());
    }
}
