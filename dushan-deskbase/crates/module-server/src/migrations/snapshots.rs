// 自动生成，勿手改。运行 pnpm db snapshot 更新。
#[rustfmt::skip]
pub const MIGRATIONS: &[super::migrate::Migration] = &[
    super::migrate::Migration {
        info: super::migrate::MigrationInfo::new("server", 1, "create_server_connection"),
        sqlite: include_str!(concat!(env!("CARGO_MANIFEST_DIR"), "/sql-snapshots/sqlite/server/0001_create_server_connection.sql")),
        mysql: include_str!(concat!(env!("CARGO_MANIFEST_DIR"), "/sql-snapshots/mysql/server/0001_create_server_connection.sql")),
        postgres: include_str!(concat!(env!("CARGO_MANIFEST_DIR"), "/sql-snapshots/postgres/server/0001_create_server_connection.sql")),
    },
    super::migrate::Migration {
        info: super::migrate::MigrationInfo::new("server", 2, "add_server_connection_user_id"),
        sqlite: include_str!(concat!(env!("CARGO_MANIFEST_DIR"), "/sql-snapshots/sqlite/server/0002_add_server_connection_user_id.sql")),
        mysql: include_str!(concat!(env!("CARGO_MANIFEST_DIR"), "/sql-snapshots/mysql/server/0002_add_server_connection_user_id.sql")),
        postgres: include_str!(concat!(env!("CARGO_MANIFEST_DIR"), "/sql-snapshots/postgres/server/0002_add_server_connection_user_id.sql")),
    },
];
