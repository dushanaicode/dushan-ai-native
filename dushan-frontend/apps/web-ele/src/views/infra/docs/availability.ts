import { $t } from '#/locales';

const OPENAPI_SCHEMA_URL = '/openapi.json';
const JSON_CONTENT_TYPE_RE =
  /\b(?:application\/json|application\/[\w.+-]+\+json)\b/i;

function evaluateOpenApiDocument(payload: unknown): boolean {
  if (!payload || typeof payload !== 'object' || Array.isArray(payload)) {
    throw new Error($t('page.infra.docs.invalidObject'));
  }
  const record = payload as Record<string, unknown>;
  if ('swagger' in record && !('openapi' in record)) {
    throw new Error($t('page.infra.docs.unsupportedSwagger'));
  }
  if (!('openapi' in record)) {
    if (
      typeof record.code === 'number' &&
      record.code !== 0 &&
      record.code !== 200
    ) {
      return false;
    }
    throw new Error($t('page.infra.docs.missingVersion'));
  }
  if (
    typeof record.openapi !== 'string' ||
    record.openapi.trim().length === 0
  ) {
    throw new Error($t('page.infra.docs.invalidVersion'));
  }
  return true;
}

export async function checkApiDocsAvailable(
  signal?: AbortSignal,
): Promise<boolean> {
  const response = await fetch(OPENAPI_SCHEMA_URL, {
    cache: 'no-store',
    headers: { Accept: 'application/json' },
    signal,
  });
  if (response.status === 404) {
    return false;
  }
  if (!response.ok) {
    throw new Error($t('page.infra.docs.httpError', [response.status]));
  }
  const contentTypeHeader = response.headers.get('content-type');
  const contentType =
    typeof contentTypeHeader === 'string' ? contentTypeHeader : '';
  if (!JSON_CONTENT_TYPE_RE.test(contentType)) {
    return false;
  }
  let payload: unknown;
  try {
    payload = await response.json();
  } catch {
    throw new Error($t('page.infra.docs.invalidJson'));
  }
  return evaluateOpenApiDocument(payload);
}
