import type { NativeRequestConfig } from '#/api/response';

import { requestClient } from '#/api/request';

export namespace AiToolApi {
  export interface Route {
    routeKey: string;
    definitionHash: string;
    module: string;
    method: 'DELETE' | 'GET' | 'PATCH' | 'POST' | 'PUT';
    path: string;
    summary: string;
    nameEn: null | string;
    permissions: string[];
    roles: string[];
    scopes: string[];
    permissionMode: 'all' | 'any';
    roleMode: 'all' | 'any';
    scopeMode: 'all' | 'any';
    requiresIdentity: boolean;
    realm: null | string;
    domain: null | string;
    effect: 'read' | 'write';
    selectableFields: string[];
    parameterSchema: null | Record<string, unknown>;
    evaluated: boolean;
    advice: 'locked' | 'not_recommended' | 'optional' | 'recommended';
    reasonZh: string;
    reasonEn: string;
    sensitiveFields: string[];
    freeTextFields: string[];
    initialFields: string[];
    tags: string[];
  }

  export interface Grant {
    routeKey: string;
    definitionHash: string;
    resultFields: string[];
  }

  export interface Catalog {
    version: number;
    catalogHash: string;
    mode: 'read_only' | 'read_write';
    routes: Route[];
    grants: Grant[];
  }

  export interface PolicyUpdate {
    version: number;
    catalogHash: string;
    grants: Grant[];
    acknowledged: string[];
  }
}

export function getCatalog(config?: NativeRequestConfig) {
  return requestClient.get<AiToolApi.Catalog>('/ai/tool/list', config);
}

export function saveCatalog(
  data: AiToolApi.PolicyUpdate,
  config?: NativeRequestConfig,
) {
  const options: NativeRequestConfig = { ...config, allowAuthReplay: false };
  return requestClient.put<true>('/ai/tool/update', data, options);
}
