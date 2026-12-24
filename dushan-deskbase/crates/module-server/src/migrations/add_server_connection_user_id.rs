use deskbase_framework::db::migrate::Dialect;
use sea_query::{ColumnDef, SchemaStatement, Table, TableStatement};

pub(super) fn statements(_: Dialect) -> Vec<SchemaStatement> {
    vec![SchemaStatement::TableStatement(TableStatement::Alter(
        Table::alter()
            .table("server_connection")
            .add_column(ColumnDef::new("user_id").string_len(128))
            .to_owned(),
    ))]
}
