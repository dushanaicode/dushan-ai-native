use super::*;
use crate::{error::JOB_CANCELLED, job::CancellationToken};

fn formula(text: &str) -> bool {
    text.starts_with(['=', '+', '-', '@', '\t', '\r'])
}

/// 若剥去连续前导单引号后以公式字符开头，则需要成对单引号转义以区分原文与保护前缀。
fn needs_formula_escape(text: &str) -> bool {
    formula(text.trim_start_matches('\''))
}

fn escape_cell(text: String) -> String {
    if needs_formula_escape(&text) {
        format!("'{text}")
    } else {
        text
    }
}

fn unescape_cell(text: &str) -> Result<&str, ()> {
    if needs_formula_escape(text) {
        text.strip_prefix('\'').ok_or(())
    } else {
        Ok(text)
    }
}

pub(super) fn read(
    exchange: &Exchange<'_>,
    bytes: &[u8],
) -> Result<Vec<(u32, ExchangeRow)>, AppError> {
    let text = std::str::from_utf8(bytes).map_err(|_| AppError::new(ENCODING_INVALID))?;
    let mut reader = ::csv::ReaderBuilder::new()
        .has_headers(false)
        .flexible(true)
        .from_reader(text.trim_start_matches('\u{feff}').as_bytes());
    let mut records = reader.records();
    let headers = records
        .next()
        .ok_or_else(|| header_invalid(""))?
        .map_err(|_| header_invalid(""))?;
    let headers = headers
        .iter()
        .map(|header| {
            unescape_cell(header)
                .map(str::to_owned)
                .map_err(|()| header_invalid(header))
        })
        .collect::<Result<Vec<_>, _>>()?;
    let columns = exchange.match_headers(&headers)?;
    let mut rows = Vec::new();
    for (index, record) in records.enumerate() {
        let record = record.map_err(|_| invalid("file"))?;
        if record.iter().all(|text| text.trim().is_empty()) {
            continue;
        }
        if record.len() != columns.len() {
            return Err(invalid("file"));
        }
        if rows.len() == exchange.dataset.limits.import_rows {
            return Err(too_many(exchange.dataset.limits.import_rows));
        }
        let number = index as u32 + 2;
        let values = columns
            .iter()
            .zip(record.iter())
            .map(|(column, text)| {
                let text = unescape_cell(text).map_err(|()| {
                    invalid(column.key)
                        .with_param("column", column.key)
                        .with_param("row", number.to_string())
                })?;
                Ok((
                    column.key.to_owned(),
                    if text.is_empty() {
                        Value::Null
                    } else {
                        Value::String(text.into())
                    },
                ))
            })
            .collect::<Result<ExchangeRow, AppError>>()?;
        rows.push((number, values));
    }
    Ok(rows)
}

pub(super) fn write(
    exchange: &Exchange<'_>,
    rows: &[ExchangeRow],
    cancellation: &CancellationToken,
) -> Result<Vec<u8>, AppError> {
    let mut writer = ::csv::Writer::from_writer(vec![0xef, 0xbb, 0xbf]);
    writer
        .write_record(exchange.headers()?.into_iter().map(escape_cell))
        .map_err(|_| invalid("file"))?;
    for (index, row) in rows.iter().enumerate() {
        if cancellation.is_cancelled() {
            return Err(AppError::new(JOB_CANCELLED));
        }
        let cells = exchange
            .dataset
            .columns
            .iter()
            .map(|column| {
                let value = exchange.export_cell(index, row, column)?;
                exchange.human_text(column, value).map(escape_cell)
            })
            .collect::<Result<Vec<_>, _>>()?;
        writer.write_record(cells).map_err(|_| invalid("file"))?;
    }
    writer.into_inner().map_err(|_| invalid("file"))
}
