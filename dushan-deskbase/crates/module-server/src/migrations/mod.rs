use deskbase_framework::db::migrate;

mod snapshots;
pub use snapshots::MIGRATIONS;

#[cfg(test)]
mod add_server_connection_user_id;
#[cfg(test)]
mod server_connection;

#[cfg(test)]
fn definitions() -> Vec<migrate::snapshot::Definition> {
    vec![
        migrate::snapshot::Definition {
            info: migrate::MigrationInfo::new("server", 1, "create_server_connection"),
            statements: server_connection::statements,
        },
        migrate::snapshot::Definition {
            info: migrate::MigrationInfo::new("server", 2, "add_server_connection_user_id"),
            statements: add_server_connection_user_id::statements,
        },
    ]
}

#[cfg(test)]
mod tests;
