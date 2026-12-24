use super::*;
use crate::{
    actor::Actor,
    db::{
        Db,
        test_support::{self, TestDb},
    },
    id::Id,
    instance::InstanceId,
    job::{
        CancellationToken, JobFuture, JobHandler, JobQueue, JobRunner, JobStatus, JobsConfig,
        PermissionLookup, SubmitJob,
    },
    maintenance::OperationGate,
};
use sea_query::{Expr, ExprTrait, Order, Query};
use std::{
    sync::{Arc, Mutex},
    time::Duration,
};

struct Handler(Box<dyn Fn(JobContext) -> JobFuture<'static> + Send + Sync>);
impl JobHandler for Handler {
    fn kind(&self) -> &'static str {
        "test.one"
    }
    fn permissions(&self) -> &'static [&'static str] {
        &[]
    }
    fn retry_safe(&self) -> bool {
        false
    }
    fn max_attempts(&self) -> i32 {
        1
    }
    fn run(&self, context: JobContext) -> JobFuture<'_> {
        (self.0)(context)
    }
}
fn success() -> Arc<dyn JobHandler> {
    Arc::new(Handler(Box::new(|_| Box::pin(async { Ok(json!({})) }))))
}
fn input(kind: &str) -> SubmitJob {
    SubmitJob {
        kind: kind.into(),
        payload: json!({}),
        priority: 0,
        run_after: None,
        submitted_by: None,
    }
}
async fn queue(test: &TestDb, handlers: Vec<Arc<dyn JobHandler>>) -> JobQueue {
    test.upgrade(crate::migrations::MIGRATIONS, 1)
        .await
        .unwrap();
    JobQueue::new(
        test.db.clone(),
        handlers,
        vec![],
        vec![],
        InstanceId::load_or_create(test.root.path()).unwrap(),
    )
    .unwrap()
}
struct NoDict;
impl DictResolver for NoDict {
    fn label(&self, _: &str, _: &str, _: crate::i18n::Language) -> Result<String, AppError> {
        panic!("unexpected dictionary lookup")
    }
    fn value(&self, _: &str, _: &str) -> Result<Option<String>, AppError> {
        panic!("unexpected dictionary lookup")
    }
    fn labels(&self, _: &str, _: crate::i18n::Language) -> Result<Vec<String>, AppError> {
        panic!("unexpected dictionary lookup")
    }
}

struct PagedJobs {
    queue: JobQueue,
    db: Db,
    requests: Mutex<Vec<u32>>,
    pages: Mutex<Vec<usize>>,
    mutate_after_first_page: Option<Vec<Id>>,
}

fn exchange(spec: &ExchangeDataset) -> Exchange<'_> {
    Exchange {
        dataset: spec,
        format: ExchangeFormat::Json,
        language: crate::i18n::Language::ZhCn,
        translator: &crate::i18n::TestTranslator,
        dictionaries: &NoDict,
    }
}
impl ExportDataset for PagedJobs {
    type Record = (Id,);
    fn key(&self, (id,): &Self::Record) -> String {
        id.to_string()
    }
    fn page<'a>(
        &'a self,
        snapshot: &'a mut ReadSnapshot<'_>,
        request: PageRequest,
    ) -> ExchangeFuture<'a, Page<Self::Record>> {
        Box::pin(async move {
            assert_eq!(request.page_size, 100);
            self.requests.lock().unwrap().push(request.page);
            snapshot
                .fetch_page(
                    &Query::select().column("id").from("fw_job").to_owned(),
                    request,
                    &[("id", Order::Asc)],
                )
                .await
        })
    }
    fn rows(&self, records: Vec<Self::Record>) -> ExchangeFuture<'_, Vec<ExchangeRow>> {
        Box::pin(async move {
            let first_page = {
                let mut pages = self.pages.lock().unwrap();
                pages.push(records.len());
                pages.len() == 1
            };
            if first_page && let Some(delete_ids) = &self.mutate_after_first_page {
                // 等量删旧 + 增新，模拟并发变更且总数不变。
                for id in delete_ids {
                    self.db
                        .execute(
                            &Query::delete()
                                .from_table("fw_job")
                                .and_where(Expr::col("id").eq(*id))
                                .to_owned(),
                        )
                        .await?;
                }
                for _ in 0..delete_ids.len() {
                    self.queue.submit(&self.db, input("test.one")).await?;
                }
            }
            Ok(records
                .into_iter()
                .map(|(id,)| BTreeMap::from([("id".into(), json!(id))]))
                .collect())
        })
    }
}

#[tokio::test]
async fn exchange_export_uses_consistent_read_snapshot_under_concurrent_equal_count_churn() {
    test_support::run(async |test| {
        let queue = queue(test, vec![success()]).await;
        let id = queue.submit(&test.db, input("test.one")).await.unwrap();
        let mut initial_ids = vec![id];
        for _ in 0..104 {
            initial_ids.push(queue.submit(&test.db, input("test.one")).await.unwrap());
        }
        initial_ids.sort();
        let expected_ids: Vec<String> = initial_ids.iter().map(ToString::to_string).collect();

        let context = queue
            .test_context(id, CancellationToken::new())
            .await
            .unwrap();
        let mut spec = ExchangeDataset {
            code: "test.jobs",
            columns: &[ExchangeColumn {
                key: "id",
                label_key: "id",
                kind: ColumnKind::Text { max_chars: 36 },
                import: ImportColumn::Required,
                dict: None,
            }],
            modes: &[],
            limits: ExchangeLimits {
                export_rows: 104,
                ..Default::default()
            },
        };
        let dataset = PagedJobs {
            queue: queue.clone(),
            db: test.db.clone(),
            requests: Mutex::new(vec![]),
            pages: Mutex::new(vec![]),
            mutate_after_first_page: None,
        };
        let output = test.root.path().join("paged.json");
        std::fs::write(&output, b"original").unwrap();
        assert_eq!(
            export(&context, &exchange(&spec), &output, &dataset)
                .await
                .unwrap_err()
                .code(),
            TOO_MANY_ROWS
        );
        assert!(dataset.pages.lock().unwrap().is_empty());
        assert_eq!(*dataset.requests.lock().unwrap(), [1]);
        assert_eq!(std::fs::read(&output).unwrap(), b"original");

        // 首批读完后删除首页与末页各 5 行并新增 10 行（总数仍为 105），导出须完整交付原主键集。
        spec.limits.export_rows = 105;
        let mut churn_ids = Vec::new();
        churn_ids.extend_from_slice(&initial_ids[1..6]);
        churn_ids.extend_from_slice(&initial_ids[100..105]);
        let churning = PagedJobs {
            queue,
            db: test.db.clone(),
            requests: Mutex::new(vec![]),
            pages: Mutex::new(vec![]),
            mutate_after_first_page: Some(churn_ids),
        };
        let result = export(&context, &exchange(&spec), &output, &churning)
            .await
            .unwrap();
        assert_eq!(result["rows"], 105);
        assert_eq!(*churning.pages.lock().unwrap(), [100, 5]);
        assert_eq!(*churning.requests.lock().unwrap(), [1, 2]);
        let bytes = std::fs::read(&output).unwrap();
        let document: serde_json::Value = serde_json::from_slice(&bytes).unwrap();
        let ids: Vec<String> = document["rows"]
            .as_array()
            .unwrap()
            .iter()
            .map(|row| row["id"].as_str().unwrap().to_owned())
            .collect();
        assert_eq!(ids, expected_ids);
        // 核实并发增删确实已落库，当前库内主键集已不同于导出的快照主键集。
        let mut live_ids: Vec<String> = test
            .rows::<(Id,)>("fw_job", &["id"])
            .await
            .into_iter()
            .map(|(job_id,)| job_id.to_string())
            .collect();
        live_ids.sort();
        assert_eq!(live_ids.len(), 105);
        assert_ne!(live_ids, expected_ids);
        assert!(!std::fs::read_dir(test.root.path()).unwrap().any(|entry| {
            entry
                .unwrap()
                .path()
                .extension()
                .is_some_and(|extension| extension == "partial")
        }));
    })
    .await;
}

#[tokio::test]
async fn export_over_limit_never_converts_rows() {
    test_support::run(async |test| {
        let queue = queue(test, vec![success()]).await;
        let id = queue.submit(&test.db, input("test.one")).await.unwrap();
        queue.submit(&test.db, input("test.one")).await.unwrap();
        let context = queue
            .test_context(id, CancellationToken::new())
            .await
            .unwrap();
        let spec = ExchangeDataset {
            code: "test.jobs",
            columns: &[ExchangeColumn {
                key: "id",
                label_key: "id",
                kind: ColumnKind::Text { max_chars: 36 },
                import: ImportColumn::Required,
                dict: None,
            }],
            modes: &[],
            limits: ExchangeLimits {
                export_rows: 1,
                ..Default::default()
            },
        };
        let dataset = PagedJobs {
            queue,
            db: test.db.clone(),
            requests: Mutex::new(vec![]),
            pages: Mutex::new(vec![]),
            mutate_after_first_page: None,
        };
        let output = test.root.path().join("over-limit.json");
        assert_eq!(
            export(&context, &exchange(&spec), &output, &dataset)
                .await
                .unwrap_err()
                .code(),
            TOO_MANY_ROWS
        );
        assert!(dataset.pages.lock().unwrap().is_empty());
        assert_eq!(*dataset.requests.lock().unwrap(), [1]);
        assert!(!output.exists());
        assert!(!std::fs::read_dir(test.root.path()).unwrap().any(|entry| {
            entry
                .unwrap()
                .path()
                .extension()
                .is_some_and(|extension| extension == "partial")
        }));
    })
    .await;
}

#[tokio::test]
async fn export_cancellation_after_conversion_stops_before_the_next_page_and_preserves_the_file() {
    struct CancelAfterRows(CancellationToken, Mutex<Vec<u32>>);
    impl ExportDataset for CancelAfterRows {
        type Record = String;
        fn key(&self, record: &Self::Record) -> String {
            record.clone()
        }
        fn page<'a>(
            &'a self,
            _: &'a mut ReadSnapshot<'_>,
            request: PageRequest,
        ) -> ExchangeFuture<'a, Page<String>> {
            Box::pin(async move {
                self.1.lock().unwrap().push(request.page);
                assert_eq!(request.page_size, 100);
                Ok(Page {
                    items: vec!["first".into()],
                    total: 101,
                    page: request.page,
                    page_size: request.page_size,
                })
            })
        }
        fn rows(&self, _: Vec<String>) -> ExchangeFuture<'_, Vec<ExchangeRow>> {
            Box::pin(async move {
                self.0.cancel();
                Ok(vec![BTreeMap::from([("name".into(), json!("first"))])])
            })
        }
    }
    test_support::run(async |test| {
        let queue = queue(test, vec![success()]).await;
        let id = queue.submit(&test.db, input("test.one")).await.unwrap();
        let token = CancellationToken::new();
        let context = queue.test_context(id, token.clone()).await.unwrap();
        let path = test.root.path().join("cancelled.json");
        std::fs::write(&path, b"original").unwrap();
        let dataset = CancelAfterRows(token, Mutex::new(vec![]));
        let error = export(&context, &exchange(&import_spec()), &path, &dataset)
            .await
            .unwrap_err();
        assert_eq!(error.code(), JOB_CANCELLED);
        assert_eq!(*dataset.1.lock().unwrap(), [1]);
        assert_eq!(std::fs::read(&path).unwrap(), b"original");
        assert!(!std::fs::read_dir(test.root.path()).unwrap().any(|entry| {
            entry
                .unwrap()
                .path()
                .extension()
                .is_some_and(|extension| extension == "partial")
        }));
    })
    .await;
}

fn import_spec() -> ExchangeDataset {
    ExchangeDataset {
        code: "test.import",
        columns: &[ExchangeColumn {
            key: "name",
            label_key: "name",
            kind: ColumnKind::Text { max_chars: 64 },
            import: ImportColumn::Required,
            dict: None,
        }],
        modes: &[ImportMode::Error],
        limits: ExchangeLimits::default(),
    }
}

fn import_exchange(spec: &ExchangeDataset) -> Exchange<'_> {
    Exchange {
        format: ExchangeFormat::Csv,
        ..exchange(spec)
    }
}

#[derive(Default)]
struct Rows {
    validated: Vec<String>,
    fail_on_write: Option<&'static str>,
    cancel_after_write: Option<CancellationToken>,
}

impl ImportDataset for Rows {
    type Prepared = String;

    fn key(&self, row: &ExchangeRow) -> String {
        row["name"].as_str().unwrap().into()
    }

    fn validate(&mut self, row: &ExchangeRow) -> Result<String, AppError> {
        let name = self.key(row);
        self.validated.push(name.clone());
        if name.starts_with("invalid") {
            return Err(AppError::new(CONFLICT).with_param("path", "name"));
        }
        Ok(name)
    }

    fn write<'a>(
        &'a self,
        tx: &'a mut Tx<'_>,
        _: &'a ExecutionContext,
        name: &'a String,
    ) -> ExchangeFuture<'a, WriteOutcome> {
        Box::pin(async move {
            if self.fail_on_write == Some(name.as_str()) {
                return Err(AppError::new(CONFLICT));
            }
            tx.execute(
                &Query::insert()
                    .into_table("exchange_rows")
                    .columns(["name"])
                    .values_panic([name.clone().into()])
                    .to_owned(),
            )
            .await?;
            if let Some(token) = &self.cancel_after_write {
                token.cancel();
            }
            Ok(match name.as_str() {
                "updated" => WriteOutcome::Updated,
                "skipped" => WriteOutcome::Skipped,
                _ => WriteOutcome::Created,
            })
        })
    }
}

#[tokio::test]
async fn import_validates_every_row_before_writing_and_rejects_duplicates() {
    test_support::run(async |test| {
        let queue = queue(test, vec![success()]).await;
        test.raw("CREATE TABLE exchange_rows (name VARCHAR(64) NOT NULL)")
            .await;
        let file = test.root.path().join("rows.csv");
        let spec = import_spec();
        for (csv, validated) in [
            (
                "name\nfirst\ninvalid-row\nlast\n",
                vec!["first", "invalid-row", "last"],
            ),
            ("name\nfirst\nfirst\nlast\n", vec!["first", "last"]),
        ] {
            std::fs::write(&file, csv).unwrap();
            let id = queue.submit(&test.db, input("test.one")).await.unwrap();
            let context = queue
                .test_context(id, CancellationToken::new())
                .await
                .unwrap();
            let mut rows = Rows::default();
            let error = import(
                &context,
                &import_exchange(&spec),
                &file,
                ImportMode::Error,
                &mut rows,
            )
            .await
            .unwrap_err();
            assert_eq!(error.code(), ROWS_INVALID);
            assert_eq!(error.params["count"], "1");
            assert_eq!(rows.validated, validated);
            assert!(
                test.rows::<(String,)>("exchange_rows", &["name"])
                    .await
                    .is_empty()
            );
        }
    })
    .await;
}

#[tokio::test]
async fn import_commits_all_outcomes_together_and_rolls_back_write_failure_or_cancellation() {
    test_support::run(async |test| {
        let queue = queue(test, vec![success()]).await;
        test.raw("CREATE TABLE exchange_rows (name VARCHAR(64) NOT NULL)").await;
        let file = test.root.path().join("rows.csv");
        std::fs::write(&file, "name\ncreated\nupdated\nskipped\n").unwrap();
        let spec = import_spec();
        for cancel in [false, true] {
            let id = queue.submit(&test.db, input("test.one")).await.unwrap();
            let token = CancellationToken::new();
            let context = queue.test_context(id, token.clone()).await.unwrap();
            let mut rows = Rows {
                fail_on_write: (!cancel).then_some("updated"),
                cancel_after_write: cancel.then_some(token),
                ..Default::default()
            };
            let error = tokio::time::timeout(Duration::from_secs(5), import(&context, &import_exchange(&spec), &file, ImportMode::Error, &mut rows)).await.unwrap().unwrap_err();
            assert_eq!(error.code(), if cancel { JOB_CANCELLED } else { CONFLICT });
            assert_eq!(rows.validated, ["created", "updated", "skipped"]);
            assert!(test.rows::<(String,)>("exchange_rows", &["name"]).await.is_empty());
        }
        let id = queue.submit(&test.db, input("test.one")).await.unwrap();
        let context = queue.test_context(id, CancellationToken::new()).await.unwrap();
        let report = tokio::time::timeout(Duration::from_secs(5), import(&context, &import_exchange(&spec), &file, ImportMode::Error, &mut Rows::default())).await.unwrap().unwrap();
        assert_eq!(report, json!({"total": 3, "created": 1, "updated": 1, "skipped": 1, "errors": [], "errorsTruncated": false}));
        assert_eq!(test.rows::<(String,)>("exchange_rows", &["name"]).await.len(), 3);
    }).await;
}

struct Permission;
impl PermissionLookup for Permission {
    fn has_permission<'a>(
        &'a self,
        _: Actor,
        _: &'a str,
    ) -> Pin<Box<dyn Future<Output = Result<bool, AppError>> + Send + 'a>> {
        Box::pin(async { Ok(true) })
    }
}

#[tokio::test]
async fn import_failure_report_caps_details_and_persists_the_complete_error_count() {
    test_support::run(async |test| {
        let file = test.root.path().join("invalid.csv");
        let csv = "name\n".to_owned()
            + &(0..205)
                .map(|index| format!("invalid-{index}\n"))
                .collect::<String>();
        std::fs::write(&file, csv).unwrap();
        let handler = Arc::new(Handler(Box::new(move |context| {
            let file = file.clone();
            Box::pin(async move {
                import(
                    &context,
                    &import_exchange(&import_spec()),
                    &file,
                    ImportMode::Error,
                    &mut Rows::default(),
                )
                .await
            })
        })));
        let queue = queue(test, vec![handler]).await;
        test.raw("CREATE TABLE exchange_rows (name VARCHAR(64) NOT NULL)")
            .await;
        let id = queue.submit(&test.db, input("test.one")).await.unwrap();
        let runner = JobRunner::start(
            queue.clone(),
            Arc::new(Permission),
            JobsConfig::new(1, 10).unwrap(),
            OperationGate::default(),
        )
        .await
        .unwrap();
        let job = tokio::time::timeout(Duration::from_secs(5), async {
            loop {
                let job = queue.get(id).await.unwrap();
                if job.status.is_terminal() {
                    break job;
                }
                tokio::time::sleep(Duration::from_millis(10)).await;
            }
        })
        .await;
        runner.stop().await.unwrap();
        let job = job.unwrap();
        assert_eq!(job.status, JobStatus::Failed);
        assert_eq!(job.error_code.as_deref(), Some(ROWS_INVALID.as_str()));
        assert_eq!(job.error_params["count"], "205");
        let report = job.result.unwrap();
        assert_eq!(report["total"], 205);
        assert_eq!(report["errorsTruncated"], true);
        let errors = report["errors"].as_array().unwrap();
        assert_eq!(errors.len(), 200);
        assert_eq!(errors[0]["row"], 2);
        assert_eq!(errors[199]["row"], 201);
        assert!(
            errors
                .iter()
                .all(|error| error["code"] == CONFLICT.as_str() && error["column"] == "name")
        );
        assert!(
            test.rows::<(String,)>("exchange_rows", &["name"])
                .await
                .is_empty()
        );
    })
    .await;
}

#[tokio::test]
async fn export_empty_page_before_expected_total_must_fail_without_replacing_file() {
    struct ShrinkingDataset;
    impl ExportDataset for ShrinkingDataset {
        type Record = (String,);
        fn key(&self, (id,): &Self::Record) -> String {
            id.clone()
        }
        fn page<'a>(
            &'a self,
            _: &'a mut ReadSnapshot<'_>,
            request: PageRequest,
        ) -> ExchangeFuture<'a, Page<Self::Record>> {
            Box::pin(async move {
                let items = if request.page == 1 {
                    (0..100).map(|i| (format!("id-{i:03}"),)).collect()
                } else {
                    vec![]
                };
                Ok(Page {
                    items,
                    total: 105,
                    page: request.page,
                    page_size: request.page_size,
                })
            })
        }
        fn rows(&self, records: Vec<Self::Record>) -> ExchangeFuture<'_, Vec<ExchangeRow>> {
            Box::pin(async move {
                Ok(records
                    .into_iter()
                    .map(|(name,)| BTreeMap::from([("name".into(), json!(name))]))
                    .collect())
            })
        }
    }
    test_support::run(async |test| {
        let queue = queue(test, vec![success()]).await;
        let id = queue.submit(&test.db, input("test.one")).await.unwrap();
        let context = queue
            .test_context(id, CancellationToken::new())
            .await
            .unwrap();
        let path = test.root.path().join("shrink.json");
        std::fs::write(&path, b"original").unwrap();
        let error = export(
            &context,
            &exchange(&import_spec()),
            &path,
            &ShrinkingDataset,
        )
        .await
        .unwrap_err();
        assert_eq!(error.code(), crate::error::DATA_VERSION_CONFLICT);
        assert_eq!(std::fs::read(&path).unwrap(), b"original");
    })
    .await;
}

#[tokio::test]
async fn export_rejects_duplicate_keys_or_total_drift_and_releases_connections_on_cancellation() {
    struct DuplicateKeyDataset;
    impl ExportDataset for DuplicateKeyDataset {
        type Record = String;
        fn key(&self, record: &Self::Record) -> String {
            record.clone()
        }
        fn page<'a>(
            &'a self,
            _: &'a mut ReadSnapshot<'_>,
            request: PageRequest,
        ) -> ExchangeFuture<'a, Page<String>> {
            Box::pin(async move {
                let items = if request.page == 1 {
                    (0..100).map(|i| format!("row-{i:03}")).collect()
                } else {
                    vec!["row-099".into(), "row-100".into()]
                };
                Ok(Page {
                    items,
                    total: 102,
                    page: request.page,
                    page_size: request.page_size,
                })
            })
        }
        fn rows(&self, records: Vec<String>) -> ExchangeFuture<'_, Vec<ExchangeRow>> {
            Box::pin(async move {
                Ok(records
                    .into_iter()
                    .map(|name| BTreeMap::from([("name".into(), json!(name))]))
                    .collect())
            })
        }
    }

    struct DriftingTotalDataset;
    impl ExportDataset for DriftingTotalDataset {
        type Record = String;
        fn key(&self, record: &Self::Record) -> String {
            record.clone()
        }
        fn page<'a>(
            &'a self,
            _: &'a mut ReadSnapshot<'_>,
            request: PageRequest,
        ) -> ExchangeFuture<'a, Page<String>> {
            Box::pin(async move {
                let (items, total) = if request.page == 1 {
                    ((0..100).map(|i| format!("row-{i:03}")).collect(), 101)
                } else {
                    (vec!["row-100".into()], 102)
                };
                Ok(Page {
                    items,
                    total,
                    page: request.page,
                    page_size: request.page_size,
                })
            })
        }
        fn rows(&self, records: Vec<String>) -> ExchangeFuture<'_, Vec<ExchangeRow>> {
            Box::pin(async move {
                Ok(records
                    .into_iter()
                    .map(|name| BTreeMap::from([("name".into(), json!(name))]))
                    .collect())
            })
        }
    }

    test_support::run(async |test| {
        let queue = queue(test, vec![success()]).await;
        let id = queue.submit(&test.db, input("test.one")).await.unwrap();
        let context = queue
            .test_context(id, CancellationToken::new())
            .await
            .unwrap();
        let path = test.root.path().join("conflict.json");
        std::fs::write(&path, b"original").unwrap();

        assert_eq!(
            export(
                &context,
                &exchange(&import_spec()),
                &path,
                &DuplicateKeyDataset
            )
            .await
            .unwrap_err()
            .code(),
            crate::error::DATA_VERSION_CONFLICT
        );
        assert_eq!(std::fs::read(&path).unwrap(), b"original");

        assert_eq!(
            export(
                &context,
                &exchange(&import_spec()),
                &path,
                &DriftingTotalDataset
            )
            .await
            .unwrap_err()
            .code(),
            crate::error::DATA_VERSION_CONFLICT
        );
        assert_eq!(std::fs::read(&path).unwrap(), b"original");

        // 连续多次失败及中途取消（超过最大连接池 4）后连接须自动回滚归还，不得泄漏。
        for _ in 0..8 {
            let job_id = queue.submit(&test.db, input("test.one")).await.unwrap();
            let token = CancellationToken::new();
            let cancelled_ctx = queue.test_context(job_id, token.clone()).await.unwrap();
            struct CancelMidExport(CancellationToken);
            impl ExportDataset for CancelMidExport {
                type Record = String;
                fn key(&self, record: &Self::Record) -> String {
                    record.clone()
                }
                fn page<'a>(
                    &'a self,
                    _: &'a mut ReadSnapshot<'_>,
                    request: PageRequest,
                ) -> ExchangeFuture<'a, Page<String>> {
                    Box::pin(async move {
                        Ok(Page {
                            items: vec!["row-001".into()],
                            total: 101,
                            page: request.page,
                            page_size: request.page_size,
                        })
                    })
                }
                fn rows(&self, _: Vec<String>) -> ExchangeFuture<'_, Vec<ExchangeRow>> {
                    Box::pin(async move {
                        self.0.cancel();
                        Ok(vec![BTreeMap::from([("name".into(), json!("row-001"))])])
                    })
                }
            }
            assert_eq!(
                export(
                    &cancelled_ctx,
                    &exchange(&import_spec()),
                    &path,
                    &CancelMidExport(token),
                )
                .await
                .unwrap_err()
                .code(),
                JOB_CANCELLED
            );
        }
        assert!(!test.rows::<(Id,)>("fw_job", &["id"]).await.is_empty());
    })
    .await;
}

#[tokio::test]
async fn export_does_not_borrow_a_second_pool_connection_while_holding_read_snapshot() {
    test_support::run(async |test| {
        let queue = queue(test, vec![success()]).await;
        let id = queue.submit(&test.db, input("test.one")).await.unwrap();
        for _ in 0..104 {
            queue.submit(&test.db, input("test.one")).await.unwrap();
        }
        let observed = Arc::new(Mutex::new(Vec::new()));
        let recorded = observed.clone();
        let context = queue
            .test_context_with_progress_observer(id, CancellationToken::new(), move |current| {
                recorded.lock().unwrap().push(current);
            })
            .await
            .unwrap();
        let spec = ExchangeDataset {
            code: "test.jobs",
            columns: &[ExchangeColumn {
                key: "id",
                label_key: "id",
                kind: ColumnKind::Text { max_chars: 36 },
                import: ImportColumn::Required,
                dict: None,
            }],
            modes: &[],
            limits: ExchangeLimits::default(),
        };
        let dataset = PagedJobs {
            queue: queue.clone(),
            db: test.db.clone(),
            requests: Mutex::new(vec![]),
            pages: Mutex::new(vec![]),
            mutate_after_first_page: None,
        };
        let output = test.root.path().join("single-conn.json");

        // 连接池上限为 4；预先占住 3 条连接，仅留 1 条给导出任务使用。
        let held = [
            test.db.begin_read_snapshot().await.unwrap(),
            test.db.begin_read_snapshot().await.unwrap(),
            test.db.begin_read_snapshot().await.unwrap(),
        ];

        let result = tokio::time::timeout(
            std::time::Duration::from_secs(2),
            export(&context, &exchange(&spec), &output, &dataset),
        )
        .await
        .expect("持有读快照期间不得二次借用连接池")
        .unwrap();

        for snapshot in held {
            snapshot.close().await.unwrap();
        }

        assert_eq!(result["rows"], 105);
        assert_eq!(*observed.lock().unwrap(), [100, 105]);
        assert_eq!(queue.get(id).await.unwrap().progress.current, Some(105));
    })
    .await;
}

#[tokio::test]
async fn late_cancel_after_export_file_lands_or_import_commits_finishes_succeeded() {
    test_support::run(async |test| {
        test.raw("CREATE TABLE exchange_rows (name VARCHAR(64) NOT NULL)")
            .await;

        // 1. 导出文件落盘后再收到迟到取消：任务必须进入 Succeeded 并保留结果摘要。
        let export_path = test.root.path().join("landed.json");
        let export_landed = Arc::new(tokio::sync::Notify::new());
        let export_release = Arc::new(tokio::sync::Barrier::new(2));
        let export_handler_path = export_path.clone();
        let export_landed_h = export_landed.clone();
        let export_release_h = export_release.clone();
        struct SingleRowExport;
        impl ExportDataset for SingleRowExport {
            type Record = String;
            fn key(&self, record: &Self::Record) -> String {
                record.clone()
            }
            fn page<'a>(
                &'a self,
                _: &'a mut ReadSnapshot<'_>,
                request: PageRequest,
            ) -> ExchangeFuture<'a, Page<String>> {
                Box::pin(async move {
                    Ok(Page {
                        items: vec!["row-1".into()],
                        total: 1,
                        page: request.page,
                        page_size: request.page_size,
                    })
                })
            }
            fn rows(&self, records: Vec<String>) -> ExchangeFuture<'_, Vec<ExchangeRow>> {
                Box::pin(async move {
                    Ok(records
                        .into_iter()
                        .map(|name| BTreeMap::from([("name".into(), json!(name))]))
                        .collect())
                })
            }
        }
        let export_handler = Arc::new(Handler(Box::new(move |context| {
            let path = export_handler_path.clone();
            let landed = export_landed_h.clone();
            let release = export_release_h.clone();
            Box::pin(async move {
                let spec = import_spec();
                let summary = export(&context, &exchange(&spec), &path, &SingleRowExport).await?;
                landed.notify_one();
                tokio::time::timeout(Duration::from_secs(5), release.wait())
                    .await
                    .expect("timed out waiting for export_release in handler");
                Ok(summary)
            })
        })));

        let queue = queue(test, vec![export_handler]).await;
        let export_id = queue.submit(&test.db, input("test.one")).await.unwrap();
        let runner = JobRunner::start(
            queue.clone(),
            Arc::new(Permission),
            JobsConfig::new(1, 10).unwrap(),
            OperationGate::default(),
        )
        .await
        .unwrap();

        tokio::time::timeout(Duration::from_secs(5), export_landed.notified())
            .await
            .expect("timed out waiting for export_landed");
        assert!(export_path.is_file());
        assert!(queue.cancel(export_id).await.unwrap());
        tokio::time::timeout(Duration::from_secs(5), export_release.wait())
            .await
            .expect("timed out waiting for export_release");

        let ended_export = tokio::time::timeout(Duration::from_secs(5), async {
            loop {
                let job = queue.get(export_id).await.unwrap();
                if job.status.is_terminal() {
                    break job;
                }
                tokio::time::sleep(Duration::from_millis(10)).await;
            }
        })
        .await
        .expect("timed out waiting for export job terminal status");
        tokio::time::timeout(Duration::from_secs(5), runner.stop())
            .await
            .expect("timed out stopping export runner")
            .unwrap();
        assert_eq!(
            ended_export.status,
            JobStatus::Succeeded,
            "导出文件已落盘，迟到取消不得把任务标为 Cancelled"
        );
        assert_eq!(
            ended_export.result,
            Some(json!({"rows": 1, "fileName": "landed.json"}))
        );
        assert!(export_path.is_file());

        // 2. 导入事务提交后再收到迟到取消：任务必须进入 Succeeded 并保留导入摘要。
        let import_path = test.root.path().join("committed.csv");
        std::fs::write(&import_path, "name\nfirst\nsecond\n").unwrap();
        let import_committed = Arc::new(tokio::sync::Notify::new());
        let import_release = Arc::new(tokio::sync::Barrier::new(2));
        let import_handler_path = import_path.clone();
        let import_committed_h = import_committed.clone();
        let import_release_h = import_release.clone();
        let import_handler = Arc::new(Handler(Box::new(move |context| {
            let path = import_handler_path.clone();
            let committed = import_committed_h.clone();
            let release = import_release_h.clone();
            Box::pin(async move {
                let spec = import_spec();
                let mut rows = Rows::default();
                let summary = import(
                    &context,
                    &import_exchange(&spec),
                    &path,
                    ImportMode::Error,
                    &mut rows,
                )
                .await?;
                committed.notify_one();
                tokio::time::timeout(Duration::from_secs(5), release.wait())
                    .await
                    .expect("timed out waiting for import_release in handler");
                Ok(summary)
            })
        })));

        let import_queue = JobQueue::new(
            test.db.clone(),
            vec![import_handler],
            vec![],
            vec![],
            InstanceId::load_or_create(test.root.path()).unwrap(),
        )
        .unwrap();
        let import_id = import_queue
            .submit(&test.db, input("test.one"))
            .await
            .unwrap();
        let import_runner = JobRunner::start(
            import_queue.clone(),
            Arc::new(Permission),
            JobsConfig::new(1, 10).unwrap(),
            OperationGate::default(),
        )
        .await
        .unwrap();

        tokio::time::timeout(Duration::from_secs(5), import_committed.notified())
            .await
            .expect("timed out waiting for import_committed");
        assert_eq!(
            test.rows::<(String,)>("exchange_rows", &["name"])
                .await
                .len(),
            2
        );
        assert!(import_queue.cancel(import_id).await.unwrap());
        tokio::time::timeout(Duration::from_secs(5), import_release.wait())
            .await
            .expect("timed out waiting for import_release");

        let ended_import = tokio::time::timeout(Duration::from_secs(5), async {
            loop {
                let job = import_queue.get(import_id).await.unwrap();
                if job.status.is_terminal() {
                    break job;
                }
                tokio::time::sleep(Duration::from_millis(10)).await;
            }
        })
        .await
        .expect("timed out waiting for import job terminal status");
        tokio::time::timeout(Duration::from_secs(5), import_runner.stop())
            .await
            .expect("timed out stopping import runner")
            .unwrap();
        assert_eq!(
            ended_import.status,
            JobStatus::Succeeded,
            "导入事务已提交，迟到取消不得把任务标为 Cancelled"
        );
        assert_eq!(
            ended_import.result,
            Some(json!({
                "total": 2,
                "created": 2,
                "updated": 0,
                "skipped": 0,
                "errors": [],
                "errorsTruncated": false
            }))
        );
    })
    .await;
}

#[tokio::test]
async fn export_rejects_missing_declared_column_across_all_formats_without_overwriting_target() {
    struct MissingColumnDataset;
    impl ExportDataset for MissingColumnDataset {
        type Record = String;
        fn key(&self, record: &Self::Record) -> String {
            record.clone()
        }
        fn page<'a>(
            &'a self,
            _: &'a mut ReadSnapshot<'_>,
            request: PageRequest,
        ) -> ExchangeFuture<'a, Page<String>> {
            Box::pin(async move {
                Ok(Page {
                    items: vec!["row-1".into()],
                    total: 1,
                    page: request.page,
                    page_size: request.page_size,
                })
            })
        }
        fn rows(&self, _: Vec<String>) -> ExchangeFuture<'_, Vec<ExchangeRow>> {
            Box::pin(async { Ok(vec![BTreeMap::new()]) })
        }
    }

    test_support::run(async |test| {
        let queue = queue(test, vec![success()]).await;
        let id = queue.submit(&test.db, input("test.one")).await.unwrap();
        let context = queue
            .test_context(id, CancellationToken::new())
            .await
            .unwrap();
        let spec = import_spec();
        for (format, filename) in [
            (ExchangeFormat::Csv, "missing.csv"),
            (ExchangeFormat::Json, "missing.json"),
            (ExchangeFormat::Xlsx, "missing.xlsx"),
        ] {
            let output = test.root.path().join(filename);
            std::fs::write(&output, b"existing-content").unwrap();
            let config = Exchange {
                format,
                ..exchange(&spec)
            };
            let error = export(&context, &config, &output, &MissingColumnDataset)
                .await
                .unwrap_err();
            assert_eq!(error.code(), crate::error::INPUT_INVALID);
            assert_eq!(
                error.params().get("column").map(String::as_str),
                Some("name")
            );
            assert_eq!(error.params().get("row").map(String::as_str), Some("1"));
            assert_eq!(
                std::fs::read(&output).unwrap(),
                b"existing-content",
                "format {filename} must not overwrite target on missing column"
            );
            assert!(!std::fs::read_dir(test.root.path()).unwrap().any(|entry| {
                entry
                    .unwrap()
                    .path()
                    .extension()
                    .is_some_and(|extension| extension == "partial")
            }));
        }
    })
    .await;
}

// 只在该导入任务内截住业务库已完成的 COMMIT 回执，队列自己的事务不受影响。
tokio::task_local! {
    static COMMIT_ACK: Option<Arc<tokio::sync::Barrier>>;
}

pub(super) async fn receive_commit_ack() -> Result<(), AppError> {
    match COMMIT_ACK.try_with(Clone::clone) {
        Err(_) => Ok(()),
        Ok(None) => Err(AppError::new(INTERNAL_UNEXPECTED)),
        Ok(Some(gate)) => {
            tokio::time::timeout(Duration::from_secs(20), async {
                gate.wait().await; // 已提交，允许测试发出取消。
                gate.wait().await; // 取消后才交付回执，强关用例不放行。
            })
            .await
            .expect("等待提交回执超时");
            Ok(())
        }
    }
}

#[derive(Clone, Copy, PartialEq, Eq)]
enum ImportFault {
    LostAck,
    DelayedAck,
    ForceClose,
    WriteFailure,
    DeferredConstraint,
}

async fn check_import_outcome(fault: ImportFault) {
    let dialect = if fault == ImportFault::DeferredConstraint {
        crate::db::migrate::Dialect::Sqlite
    } else {
        test_support::dialect()
    };
    test_support::run_on(dialect, async |test| {
        if fault == ImportFault::DeferredConstraint {
            test.raw("CREATE TABLE valid_names (name TEXT PRIMARY KEY)")
                .await;
            test.raw(
                "CREATE TABLE exchange_rows (name TEXT NOT NULL \
                 REFERENCES valid_names(name) DEFERRABLE INITIALLY DEFERRED)",
            )
            .await;
        } else {
            test.raw("CREATE TABLE exchange_rows (name VARCHAR(64) NOT NULL)")
                .await;
        }
        let file = test.root.path().join("commit.csv");
        std::fs::write(&file, "name\nfirst\nsecond\n").unwrap();
        let gate = Arc::new(tokio::sync::Barrier::new(2));
        let hold_ack = matches!(fault, ImportFault::DelayedAck | ImportFault::ForceClose);
        let signal = hold_ack.then(|| gate.clone());
        let calls = Arc::new(std::sync::atomic::AtomicUsize::new(0));
        let counter = calls.clone();
        let handler = Arc::new(Handler(Box::new(move |context| {
            counter.fetch_add(1, std::sync::atomic::Ordering::SeqCst);
            let file = file.clone();
            Box::pin(COMMIT_ACK.scope(signal.clone(), async move {
                let mut rows = Rows {
                    fail_on_write: (fault == ImportFault::WriteFailure).then_some("second"),
                    ..Default::default()
                };
                import(
                    &context,
                    &import_exchange(&import_spec()),
                    &file,
                    ImportMode::Error,
                    &mut rows,
                )
                .await
            }))
        })));
        let queue = queue(test, vec![handler]).await;
        let id = queue.submit(&test.db, input("test.one")).await.unwrap();
        let runner = JobRunner::start(
            queue.clone(),
            Arc::new(Permission),
            JobsConfig::new(1, 30).unwrap(),
            OperationGate::default(),
        )
        .await
        .unwrap();
        tokio::time::timeout(Duration::from_secs(5), async {
            if hold_ack {
                gate.wait().await;
                assert!(queue.cancel(id).await.unwrap());
                if fault == ImportFault::ForceClose {
                    return;
                }
                gate.wait().await;
            }
            while !queue.get(id).await.unwrap().status.is_terminal() {
                tokio::time::sleep(Duration::from_millis(10)).await;
            }
        })
        .await
        .unwrap();
        tokio::time::timeout(Duration::from_secs(15), runner.stop())
            .await
            .unwrap()
            .unwrap();
        let job = queue.get(id).await.unwrap();
        assert_eq!(calls.load(std::sync::atomic::Ordering::SeqCst), 1);
        assert_eq!(job.attempts, 1);
        let rows = test.rows::<(String,)>("exchange_rows", &["name"]).await;
        if fault == ImportFault::DelayedAck {
            assert_eq!(rows.len(), 2);
            assert_eq!(job.status, JobStatus::Succeeded);
            assert_eq!(job.result.unwrap()["created"], 2);
            assert!(job.error_code.is_none());
            return;
        }
        assert!(job.result.is_none());
        if matches!(
            fault,
            ImportFault::WriteFailure | ImportFault::DeferredConstraint
        ) {
            assert!(rows.is_empty());
            assert_eq!(job.status, JobStatus::Failed);
            let code = if fault == ImportFault::WriteFailure {
                CONFLICT
            } else {
                INTERNAL_UNEXPECTED
            };
            assert_eq!(job.error_code.as_deref(), Some(code.as_str()));
        } else {
            assert_eq!(rows.len(), 2);
            assert_eq!(job.status, JobStatus::NeedsReview);
            assert!(job.error_code.is_none());
        }
    })
    .await;
}

#[tokio::test]
async fn import_lost_commit_ack_requires_review() {
    check_import_outcome(ImportFault::LostAck).await;
}

#[tokio::test]
async fn import_confirmed_after_cancel_stays_successful() {
    check_import_outcome(ImportFault::DelayedAck).await;
}

#[tokio::test]
async fn import_forced_close_before_commit_ack_requires_review() {
    check_import_outcome(ImportFault::ForceClose).await;
}

#[tokio::test]
async fn import_explicit_rollback_stays_failed() {
    check_import_outcome(ImportFault::WriteFailure).await;
}

#[tokio::test]
async fn import_rejected_by_deferred_constraint_stays_failed() {
    check_import_outcome(ImportFault::DeferredConstraint).await;
}
