use super::*;

#[test]
fn admission_is_held_until_execution_log_is_written() {
    use tracing_subscriber::{Layer, layer::SubscriberExt};
    struct AdmissionAudit {
        gate: OperationGate,
        maintenance: bool,
        events: Arc<std::sync::atomic::AtomicUsize>,
    }
    impl<S: tracing::Subscriber> Layer<S> for AdmissionAudit {
        fn on_event(
            &self,
            event: &tracing::Event<'_>,
            _: tracing_subscriber::layer::Context<'_, S>,
        ) {
            if event.metadata().fields().field("outcome").is_none() {
                return;
            }
            self.events
                .fetch_add(1, std::sync::atomic::Ordering::Relaxed);
            let attempt = pin!(self.gate.quiesce()).poll(&mut Context::from_waker(Waker::noop()));
            if self.maintenance {
                assert!(
                    matches!(attempt, Poll::Ready(Err(error)) if error.code() == crate::maintenance::OPERATION_BUSY)
                );
            } else {
                assert!(attempt.is_pending(), "共享许可必须覆盖日志写入");
            }
        }
    }
    let _guard = IPC_TEST_LOCK.lock().unwrap();
    for command in ["app_test", "app_maintenance"] {
        let context = test_context(0);
        let events = Arc::new(std::sync::atomic::AtomicUsize::new(0));
        let subscriber = tracing_subscriber::registry().with(AdmissionAudit {
            gate: context.gate.clone(),
            maintenance: command == "app_maintenance",
            events: events.clone(),
        });
        tracing::subscriber::with_default(subscriber, || {
            ready(execute(&context, command, |_| async { Ok(()) })).unwrap();
        });
        assert_eq!(events.load(std::sync::atomic::Ordering::Relaxed), 1);
        drop(ready(context.gate.quiesce()).unwrap());
    }
}

#[test]
fn execution_logs_only_operation_metadata_for_all_entry_levels() {
    let _guard = IPC_TEST_LOCK.lock().unwrap();
    let bytes = Arc::new(Mutex::new(Vec::new()));
    let writer = LogBuffer(bytes.clone());
    let subscriber = tracing_subscriber::fmt()
        .json()
        .with_writer(move || writer.clone())
        .finish();
    let context = test_context(42);
    let input = "private-command-input";
    let mut expected = Vec::new();
    tracing::subscriber::with_default(subscriber, || {
        let trace = ready(execute(&context, "app_test", |invocation| async move {
            assert_eq!(input, "private-command-input");
            Ok(invocation.execution.trace_id)
        }))
        .unwrap();
        expected.push(("app_test", "success".to_owned(), trace));
        let error = ready(execute(&context, "app_test", |_| async {
            Err::<(), _>(AppError::new(INPUT_INVALID))
        }))
        .unwrap_err();
        expected.push(("app_test", error.code, error.trace_id));
        let trace = ready(execute_public(
            &context,
            "app_public",
            |invocation| async move { Ok(invocation.trace_id) },
        ))
        .unwrap();
        expected.push(("app_public", "success".to_owned(), trace));
        let trace = ready(execute_session(
            &context,
            "app_session",
            |invocation| async move { Ok(invocation.execution.trace_id) },
        ))
        .unwrap();
        expected.push(("app_session", "success".to_owned(), trace));
        for command in ["app_test_denied", "disabled_test_denied"] {
            let error = ready(execute(&context, command, |_| async {
                must_not_run("must not execute")
            }))
            .unwrap_err();
            expected.push((command, error.code, error.trace_id));
        }
    });
    let text = String::from_utf8(bytes.lock().unwrap().clone()).unwrap();
    assert!(!text.contains(input));
    let records: Vec<serde_json::Value> = text
        .lines()
        .map(|line| serde_json::from_str::<serde_json::Value>(line).unwrap())
        .filter(|record| record["fields"]["message"] == "IPC 执行")
        .collect();
    assert_eq!(records.len(), expected.len(), "{text}");
    for (record, (command, outcome, trace)) in records.iter().zip(expected) {
        let duration = record["fields"]["duration_ms"].as_i64().unwrap();
        assert!(duration >= 0);
        assert_eq!(
            record["fields"],
            serde_json::json!({
                "message": "IPC 执行", "command": command, "module": command.split_once('_').unwrap().0,
                "outcome": outcome, "trace_id": trace, "duration_ms": duration,
            })
        );
    }
}

#[test]
fn command_logs_include_context_duration_and_error_levels() {
    let _guard = IPC_TEST_LOCK.lock().unwrap();
    let bytes = Arc::new(Mutex::new(Vec::new()));
    let writer = LogBuffer(bytes.clone());
    let subscriber = tracing_subscriber::fmt()
        .json()
        .with_max_level(tracing::Level::DEBUG)
        .with_writer(move || writer.clone())
        .finish();
    tracing::subscriber::with_default(subscriber, || {
        assert_eq!(
            ready(execute(
                &test_context(42),
                "app_about_get",
                |value| async move { Ok(value.value) }
            ))
            .unwrap(),
            42
        );
        ready(execute(&test_context(0), "app_about_get", |_| async {
            Err::<(), _>(AppError::new(INPUT_INVALID).with_param("path", "logging.level"))
        }))
        .unwrap_err();
        ready(execute(&test_context(0), "app_about_get", |_| async {
            Err::<(), _>(AppError::new(INTERNAL_UNEXPECTED).with_source(
                AppError::new(INTERNAL_UNEXPECTED).with_source(io::Error::other("root cause")),
            ))
        }))
        .unwrap_err();
    });
    let text = String::from_utf8(bytes.lock().unwrap().clone()).unwrap();
    let records: Vec<serde_json::Value> = text
        .lines()
        .map(|line| serde_json::from_str::<serde_json::Value>(line).unwrap())
        .filter(|record| record["fields"]["message"] != "IPC 执行")
        .collect();
    assert_eq!(records.len(), 3, "{text}");
    for record in &records {
        assert_eq!(record["span"]["command"], "app_about_get");
        assert_eq!(
            Uuid::parse_str(record["span"]["trace_id"].as_str().unwrap())
                .unwrap()
                .get_version_num(),
            7
        );
    }
    assert_eq!(records[0]["level"], "DEBUG");
    assert!(records[0]["fields"]["elapsed_ms"].is_number());
    assert_eq!(records[1]["level"], "WARN");
    assert!(
        records[1]["fields"]["params"]
            .as_str()
            .unwrap()
            .contains("logging.level")
    );
    assert_eq!(records[2]["level"], "ERROR");
    let chain = records[2]["fields"]["source_chain"].as_str().unwrap();
    assert!(chain.contains("app.internal.unexpected"));
    assert!(chain.contains("io:Other"));
    assert!(!chain.contains("root cause"));
}

#[test]
fn business_and_internal_errors_redact_free_text_in_persistent_logs_and_ipc() {
    let _guard = IPC_TEST_LOCK.lock().unwrap();
    let root = tempfile::Builder::new()
        .prefix("deskbase-ipc-log-")
        .tempdir_in(std::env::temp_dir())
        .unwrap();
    let config = crate::logging::LoggingConfig::default();
    let (subscriber, guard, _) = crate::logging::build_subscriber_for_test(root.path(), &config);
    let backend_code = crate::error::ErrorCode::new("backend.server.error");
    let origin_code = crate::error::ErrorCode::new("backend.auth.origin_denied");
    let (backend_ipc, origin_ipc, internal_ipc) =
        tracing::subscriber::with_default(subscriber, || {
            let backend = ready(execute(&test_context(0), "app_about_get", |_| async {
                Err::<(), _>(
                    AppError::new(backend_code)
                        .with_param("serverCode", "1003003000")
                        .with_param("serverMessage", "UPSTREAM_PII_BODY_SENTINEL")
                        .with_param("field", "UPSTREAM_FIELD_NAME")
                        .with_param("path", "UPSTREAM_REMOTE_PATH"),
                )
            }))
            .unwrap_err();
            let origin = ready(execute(&test_context(0), "app_about_get", |_| async {
                Err::<(), _>(
                    AppError::new(origin_code)
                        .with_param("serverCode", "1004008")
                        .with_param("origin", "http://tauri.localhost")
                        .with_param("detail", "UPSTREAM_ORIGIN_BODY"),
                )
            }))
            .unwrap_err();
            let internal = ready(execute(&test_context(0), "app_about_get", |_| async {
                Err::<(), _>(
                    AppError::new(INTERNAL_UNEXPECTED)
                        .with_param("secret", "PRIVATE_PARAM_BODY")
                        .with_source(AppError::new(backend_code).with_source(io::Error::new(
                            io::ErrorKind::InvalidData,
                            "UPSTREAM_INTERNAL_SOURCE_BODY",
                        ))),
                )
            }))
            .unwrap_err();
            (backend, origin, internal)
        });
    drop(guard);

    assert_eq!(
        backend_ipc.params,
        BTreeMap::from([("serverCode".into(), "1003003000".into())])
    );
    assert_eq!(
        origin_ipc.params,
        BTreeMap::from([
            ("origin".into(), "http://tauri.localhost".into()),
            ("serverCode".into(), "1004008".into()),
        ])
    );
    assert!(internal_ipc.params.is_empty());

    let log_file = std::fs::read_dir(root.path().join("logs"))
        .unwrap()
        .next()
        .unwrap()
        .unwrap()
        .path();
    let content = std::fs::read_to_string(log_file).unwrap();
    for forbidden in [
        "UPSTREAM_PII_BODY_SENTINEL",
        "UPSTREAM_FIELD_NAME",
        "UPSTREAM_REMOTE_PATH",
        "UPSTREAM_ORIGIN_BODY",
        "PRIVATE_PARAM_BODY",
        "UPSTREAM_INTERNAL_SOURCE_BODY",
    ] {
        assert!(
            !content.contains(forbidden),
            "persistent log leaked {forbidden}: {content}"
        );
    }
    assert!(content.contains(&backend_ipc.trace_id), "{content}");
    assert!(content.contains("1003003000"), "{content}");
    assert!(content.contains(&internal_ipc.trace_id), "{content}");
    assert!(content.contains("io:InvalidData"), "{content}");
}

#[test]
fn project_error_logs_business_and_internal_errors_with_trace_id_and_redacts_free_text() {
    let _guard = IPC_TEST_LOCK.lock().unwrap();
    let root = tempfile::Builder::new()
        .prefix("deskbase-ipc-project-log-")
        .tempdir_in(std::env::temp_dir())
        .unwrap();
    let config = crate::logging::LoggingConfig::default();
    let (subscriber, guard, _) = crate::logging::build_subscriber_for_test(root.path(), &config);
    let backend_code = crate::error::ErrorCode::new("backend.server.error");
    let (business_ipc, internal_ipc) = tracing::subscriber::with_default(subscriber, || {
        let business = project_error(
            AppError::new(backend_code)
                .with_param("serverCode", "503")
                .with_param("serverMessage", "RAW_PROJECTED_FREE_TEXT"),
            "trace-projected-biz",
        );
        let internal = project_error(
            AppError::new(INTERNAL_UNEXPECTED)
                .with_param("secret", "RAW_PROJECTED_SECRET")
                .with_source(io::Error::other("RAW_PROJECTED_CAUSE")),
            "trace-projected-int",
        );
        (business, internal)
    });
    drop(guard);

    assert_eq!(business_ipc.code, "backend.server.error");
    assert_eq!(business_ipc.trace_id, "trace-projected-biz");
    assert_eq!(
        business_ipc.params,
        BTreeMap::from([("serverCode".into(), "503".into())])
    );
    assert_eq!(internal_ipc.code, "app.internal.unexpected");
    assert_eq!(internal_ipc.trace_id, "trace-projected-int");
    assert!(internal_ipc.params.is_empty());

    let log_file = std::fs::read_dir(root.path().join("logs"))
        .unwrap()
        .next()
        .unwrap()
        .unwrap()
        .path();
    let content = std::fs::read_to_string(log_file).unwrap();
    assert!(content.contains("trace-projected-biz"), "{content}");
    assert!(content.contains("503"), "{content}");
    assert!(content.contains("trace-projected-int"), "{content}");
    assert!(content.contains("io:Other"), "{content}");
    for forbidden in [
        "RAW_PROJECTED_FREE_TEXT",
        "RAW_PROJECTED_SECRET",
        "RAW_PROJECTED_CAUSE",
    ] {
        assert!(
            !content.contains(forbidden),
            "projected error log leaked {forbidden}: {content}"
        );
    }
}
