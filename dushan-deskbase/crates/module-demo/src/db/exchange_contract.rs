use super::*;

#[tokio::test]
async fn exchange_is_atomic_and_filtered() {
    test_support::run(async |test| {
        let f = Fixture::new(test).await;
        for index in 0..105 { f.create(&format!("item-{index:03}"), "private note 汉字").await; }
        f.service.sample_create(&f.actor, DemoSampleCreate { code: "excluded".into(), title: "excluded".into(), note: "".into() }).await.unwrap();
        let other = f.other();
        f.service.sample_create(&other, DemoSampleCreate { code: "foreign".into(), title: "match foreign".into(), note: "FOREIGN_SENTINEL".into() }).await.unwrap();
        let spec = exchange::dataset();
        let translator = TestTranslator;
        let resolver = exchange::Resolver(&translator);
        for format in [ExchangeFormat::Json, ExchangeFormat::Csv, ExchangeFormat::Xlsx] {
            let first = f.list(Some("match")).await.items.remove(0);
            let job = f.service.measure_start(&f.queue, &f.actor, DemoMeasureInput { samples: vec![version(&first)] }).await.unwrap();
            f.run(job.job_id).await.unwrap();
            let path = test.root.path().join(format!("export.{}", format.extension()));
            let job = f.export(&path, format, DemoExportOptions { keyword: Some("match".into()), stage: None }).await.unwrap();
            let payload = f.queue.get(job.job_id).await.unwrap().payload.to_string();
            assert!(!payload.contains("private note"));
            assert!(!payload.contains("export."));
            assert_eq!(f.run(job.job_id).await.unwrap()["rows"], 105);
            let exchange = Exchange { dataset: &spec, format, language: Language::ZhCn, translator: &translator, dictionaries: &resolver };
            let rows = exchange.read(&fs::read(&path).unwrap()).unwrap();
            assert_eq!(rows.len(), 105);
            assert!(rows.iter().all(|(_, row)| row.keys().map(String::as_str).collect::<Vec<_>>() == ["code", "note", "stage", "title"]));
            assert!(!serde_json::to_string(&rows).unwrap().contains("FOREIGN_SENTINEL"));
            while f.list(Some("match")).await.total > 0 {
                for sample in f.list(Some("match")).await.items { f.service.sample_delete(&f.actor, version(&sample)).await.unwrap(); }
            }
            for (mode, expected_created, expected_skipped) in [(DemoImportMode::Error, 105, 0), (DemoImportMode::Skip, 0, 105)] {
                let job = f.import(&path, format, mode).await.unwrap();
                let report = f.run(job.job_id).await.unwrap();
                assert_eq!(report["created"], expected_created);
                assert_eq!(report["skipped"], expected_skipped);
            }
            assert_eq!(f.service.overview_get(&f.actor).await.unwrap().ready, 0);
            let duplicate = f.import(&path, format, DemoImportMode::Error).await.unwrap();
            assert_eq!(f.run(duplicate.job_id).await.unwrap_err().code(), deskbase_framework::exchange::ROWS_INVALID);
            assert_eq!(f.list(None).await.total, 106);
            let invalid_rows = [
                BTreeMap::from([("code".into(), json!("valid-first")), ("title".into(), json!("new")), ("note".into(), json!("")), ("stage".into(), json!("ready"))]),
                BTreeMap::from([("code".into(), json!("invalid-second")), ("title".into(), json!("")), ("note".into(), json!("")), ("stage".into(), json!("draft"))]),
            ];
            let invalid = test.root.path().join(format!("invalid.{}", format.extension()));
            fs::write(&invalid, exchange.write(&invalid_rows, &CancellationToken::new()).unwrap()).unwrap();
            let job = f.import(&invalid, format, DemoImportMode::Skip).await.unwrap();
            assert_eq!(f.run(job.job_id).await.unwrap_err().code(), deskbase_framework::exchange::ROWS_INVALID);
            assert_eq!(f.list(Some("valid-first")).await.total, 0);
        }
        // 完整校验通过后，第二条实际写入失败，第一条也必须回滚。
        let trigger: String = match test.db.dialect() {
            Dialect::Sqlite => "CREATE TRIGGER demo_reject BEFORE INSERT ON demo_sample WHEN NEW.code = 'blocked' BEGIN SELECT RAISE(ABORT, 'demo rollback'); END".into(),
            Dialect::Mysql => "CREATE TRIGGER demo_reject BEFORE INSERT ON demo_sample FOR EACH ROW BEGIN IF NEW.code = 'blocked' THEN SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = 'demo rollback'; END IF; END".into(),
            Dialect::Postgres => "CREATE FUNCTION demo_reject_fn() RETURNS trigger LANGUAGE plpgsql AS $$ BEGIN IF NEW.code = 'blocked' THEN RAISE EXCEPTION 'demo rollback'; END IF; RETURN NEW; END $$; CREATE TRIGGER demo_reject BEFORE INSERT ON demo_sample FOR EACH ROW EXECUTE FUNCTION demo_reject_fn()".into(),
        };
        test.raw(&trigger).await;
        let exchange = Exchange { dataset: &spec, format: ExchangeFormat::Json, language: Language::ZhCn, translator: &translator, dictionaries: &resolver };
        let rows = ["rollback-good", "blocked"].map(|code| BTreeMap::from([("code".into(), json!(code)), ("title".into(), json!("rollback")), ("note".into(), json!("")), ("stage".into(), json!("draft"))]));
        let path = test.root.path().join("rollback.json");
        fs::write(&path, exchange.write(&rows, &CancellationToken::new()).unwrap()).unwrap();
        let job = f.import(&path, ExchangeFormat::Json, DemoImportMode::Error).await.unwrap();
        assert!(f.run(job.job_id).await.is_err());
        assert_eq!(f.list(Some("rollback")).await.total, 0);
        f.registry.stop().await.unwrap();
    }).await;
}

#[tokio::test]
async fn demo_export_preserves_exact_primary_key_set_under_concurrent_equal_count_churn() {
    test_support::run(async |test| {
        let f = Fixture::new(test).await;
        let mut created = Vec::new();
        for index in 0..105 {
            created.push(f.create(&format!("snap-{index:03}"), "snapshot note").await);
        }
        let expected_codes: std::collections::BTreeSet<String> =
            created.iter().map(|sample| sample.code.clone()).collect();
        let delete_targets: Vec<DemoSampleVersion> = [0, 1, 102, 103, 104]
            .into_iter()
            .map(|idx| version(&created[idx]))
            .collect();

        let path = test.root.path().join("snapshot-churn.json");
        let submitted = f
            .export(
                &path,
                ExchangeFormat::Json,
                DemoExportOptions {
                    keyword: None,
                    stage: None,
                },
            )
            .await
            .unwrap();

        let delete_targets = Arc::new(Mutex::new(Some(delete_targets)));
        let writer_service = f.service.clone();
        let writer_actor_id = f.actor.actor;
        let context = f
            .queue
            .test_context_with_async_progress_observer(
                submitted.job_id,
                CancellationToken::new(),
                move |current| {
                    let targets = if current == 100 {
                        delete_targets.lock().unwrap().take()
                    } else {
                        None
                    };
                    let writer_service = writer_service.clone();
                    Box::pin(async move {
                        let Some(targets) = targets else {
                            return;
                        };
                        let writer_actor =
                            ExecutionContext::new(writer_actor_id, "concurrent-churn");
                        for target in targets {
                            writer_service
                                .sample_delete(&writer_actor, target)
                                .await
                                .unwrap();
                        }
                        for index in 0..5 {
                            writer_service
                                .sample_create(
                                    &writer_actor,
                                    DemoSampleCreate {
                                        code: format!("churn-{index:02}"),
                                        title: format!("churn title {index:02}"),
                                        note: "concurrent".into(),
                                    },
                                )
                                .await
                                .unwrap();
                        }
                    })
                },
            )
            .await
            .unwrap();

        let result = f.handler("demo.sample_export").run(context).await.unwrap();
        assert_eq!(result["rows"], 105);

        let spec = exchange::dataset();
        let translator = TestTranslator;
        let resolver = exchange::Resolver(&translator);
        let view = Exchange {
            dataset: &spec,
            format: ExchangeFormat::Json,
            language: Language::ZhCn,
            translator: &translator,
            dictionaries: &resolver,
        };
        let exported = view.read(&fs::read(&path).unwrap()).unwrap();
        assert_eq!(exported.len(), 105);
        let exported_codes: std::collections::BTreeSet<String> = exported
            .iter()
            .map(|(_, row)| row["code"].as_str().unwrap().to_owned())
            .collect();
        assert_eq!(exported_codes, expected_codes);

        // 确认并发等量增删已在主表生效（总数仍为 105，但内容已变更）。
        let page1 = f.list(None).await;
        assert_eq!(page1.total, 105);
        assert!(page1.items.iter().any(|sample| sample.code == "churn-00"));
        assert!(!page1.items.iter().any(|sample| sample.code == "snap-104"));

        f.registry.stop().await.unwrap();
    })
    .await;
}

#[tokio::test]
async fn demo_csv_round_trip_preserves_quotes_formulas_and_empty_note_and_rejects_unescaped() {
    test_support::run(async |test| {
        let f = Fixture::new(test).await;
        let cases = [
            ("rt-01", "-北", ""),
            ("rt-02", "'-北", "'-备注"),
            ("rt-03", "''-北", "=1+1"),
            ("rt-04", "=SUM(A1:A2)", "''"),
            ("rt-05", "'", "'abc"),
            ("rt-06", "+cmd", "@macro"),
        ];
        for (code, title, note) in cases {
            f.service
                .sample_create(
                    &f.actor,
                    DemoSampleCreate {
                        code: code.into(),
                        title: title.into(),
                        note: note.into(),
                    },
                )
                .await
                .unwrap();
        }

        let path = test.root.path().join("quotes-formulas.csv");
        let export_job = f
            .export(
                &path,
                ExchangeFormat::Csv,
                DemoExportOptions {
                    keyword: None,
                    stage: None,
                },
            )
            .await
            .unwrap();
        assert_eq!(f.run(export_job.job_id).await.unwrap()["rows"], 6);

        let csv_text = fs::read_to_string(&path).unwrap();
        assert!(csv_text.contains("'-北"));
        assert!(csv_text.contains("''-北"));
        assert!(csv_text.contains("'''-北"));

        for sample in f.list(None).await.items {
            f.service
                .sample_delete(&f.actor, version(&sample))
                .await
                .unwrap();
        }
        assert_eq!(f.list(None).await.total, 0);

        let import_job = f
            .import(&path, ExchangeFormat::Csv, DemoImportMode::Error)
            .await
            .unwrap();
        assert_eq!(f.run(import_job.job_id).await.unwrap()["created"], 6);

        let restored: BTreeMap<String, (String, String)> = f
            .list(None)
            .await
            .items
            .into_iter()
            .map(|sample| (sample.code, (sample.title, sample.note)))
            .collect();
        for (code, title, note) in cases {
            assert_eq!(
                restored.get(code),
                Some(&(title.to_owned(), note.to_owned())),
                "round-trip mismatch for {code}"
            );
        }

        let unescaped = test.root.path().join("unescaped-formula.csv");
        fs::write(&unescaped, "code,title,note,stage\nrt-99,-北,,draft\n").unwrap();
        let bad_job = f
            .import(&unescaped, ExchangeFormat::Csv, DemoImportMode::Error)
            .await
            .unwrap();
        let error = f.run(bad_job.job_id).await.unwrap_err();
        assert_eq!(error.code(), deskbase_framework::error::INPUT_INVALID);
        assert_eq!(error.params()["path"], "title");
        assert_eq!(f.list(Some("rt-99")).await.total, 0);

        f.registry.stop().await.unwrap();
    })
    .await;
}
