use deskbase_framework::db::migrate::{Dialect, create_table};
use sea_query::{ColumnDef, SchemaStatement, TableStatement};

pub(super) fn statements(dialect: Dialect) -> Vec<SchemaStatement> {
    vec![SchemaStatement::TableStatement(TableStatement::Create(
        create_table(dialect, "server_connection")
            .col(
                ColumnDef::new("owner_id")
                    .string_len(36)
                    .not_null()
                    .primary_key(),
            )
            .col(ColumnDef::new("server_url").string_len(512).not_null())
            .col(ColumnDef::new("username").string_len(128).not_null())
            .col(ColumnDef::new("auto_connect").boolean().not_null())
            .col(ColumnDef::new("updated_at").big_integer().not_null())
            .to_owned(),
    ))]
}
