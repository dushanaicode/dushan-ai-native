use deskbase_framework::{
    db::Db,
    error::{AppError, DATA_VERSION_CONFLICT},
    id::Id,
    time::Timestamp,
};
use sea_query::{Expr, ExprTrait, Query};

use crate::safe;

const TABLE: &str = "server_connection";

#[derive(Clone, Debug, sqlx::FromRow)]
pub(crate) struct ConnectionRow {
    pub(crate) server_url: String,
    // 数据库的 username 列保存会员登录手机号。
    #[sqlx(rename = "username")]
    pub(crate) mobile: String,
    pub(crate) user_id: Option<String>,
    pub(crate) auto_connect: bool,
}

pub(crate) async fn load_connection(
    db: &Db,
    owner_id: Id,
) -> Result<Option<ConnectionRow>, AppError> {
    let query = Query::select()
        .columns(["server_url", "username", "user_id", "auto_connect"])
        .from(TABLE)
        .and_where(Expr::col("owner_id").eq(owner_id))
        .to_owned();
    db.fetch_optional(&query).await.map_err(safe)
}

pub(crate) async fn upsert_connection(
    db: &Db,
    owner_id: Id,
    record: &ConnectionRow,
) -> Result<(), AppError> {
    let now = Timestamp::now();
    let mut tx = db.begin().await.map_err(safe)?;
    let existing: Option<(String,)> = tx
        .fetch_optional(
            &Query::select()
                .column("owner_id")
                .from(TABLE)
                .and_where(Expr::col("owner_id").eq(owner_id))
                .to_owned(),
        )
        .await
        .map_err(safe)?;
    let changed = if existing.is_some() {
        tx.execute(
            &Query::update()
                .table(TABLE)
                .values([
                    ("server_url", record.server_url.clone().into()),
                    ("username", record.mobile.clone().into()),
                    ("user_id", record.user_id.clone().into()),
                    ("auto_connect", record.auto_connect.into()),
                    ("updated_at", now.into()),
                ])
                .and_where(Expr::col("owner_id").eq(owner_id))
                .to_owned(),
        )
        .await
        .map_err(safe)?
    } else {
        tx.execute(
            &Query::insert()
                .into_table(TABLE)
                .columns([
                    "owner_id",
                    "server_url",
                    "username",
                    "user_id",
                    "auto_connect",
                    "updated_at",
                ])
                .values_panic([
                    owner_id.into(),
                    record.server_url.clone().into(),
                    record.mobile.clone().into(),
                    record.user_id.clone().into(),
                    record.auto_connect.into(),
                    now.into(),
                ])
                .to_owned(),
        )
        .await
        .map_err(safe)?
    };
    if changed != 1 {
        tx.rollback().await.map_err(safe)?;
        return Err(AppError::new(DATA_VERSION_CONFLICT));
    }
    tx.commit().await.map_err(safe)
}

pub(crate) async fn disable_auto_connect(
    db: &Db,
    owner_id: Id,
    row: &ConnectionRow,
) -> Result<(), AppError> {
    let subject = match &row.user_id {
        Some(id) => Expr::col("user_id").eq(id),
        None => Expr::col("user_id").is_null(),
    };
    let statement = Query::update()
        .table(TABLE)
        .value("auto_connect", false)
        .value("updated_at", Timestamp::now())
        .and_where(Expr::col("owner_id").eq(owner_id))
        .and_where(Expr::col("auto_connect").eq(true))
        .and_where(Expr::col("server_url").eq(&row.server_url))
        .and_where(Expr::col("username").eq(&row.mobile))
        .and_where(subject)
        .to_owned();
    if db.execute(&statement).await.map_err(safe)? != 1 {
        return Err(AppError::new(DATA_VERSION_CONFLICT));
    }
    Ok(())
}
