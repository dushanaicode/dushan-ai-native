import type {
  BreadcrumbItem,
  FileConfigSimple,
  FileObject,
  ViewMode,
} from './typing';

import type { InfraFileApi } from '#/api/infra/file';

import { computed, onScopeDispose, ref, watch } from 'vue';

import { $t } from '@vben/locales';
import { triggerDownload } from '@vben/utils';

import { takeErrorMessage } from '#/api/error-feedback';
import {
  createDirectory,
  deleteByKey,
  deleteByKeys,
  listObjects,
  parseListObjectsResult,
  renameFile,
  searchFiles,
  uploadFile,
} from '#/api/infra/file';
import { getSimpleFileConfigList } from '#/api/infra/file-config';
import { resolveFileUrl } from '#/services/file/file-access';
import { useSessionOperation } from '#/services/session/operation';

function parseModifiedTime(value?: null | string) {
  if (!value) return 0;
  const normalized =
    /^\d{4}-\d{2}-\d{2}[T ]\d{2}:\d{2}(?::\d{2}(?:\.\d+)?)?$/.test(value)
      ? `${value.replace(' ', 'T')}Z`
      : value;
  const timestamp = Date.parse(normalized);
  return Number.isNaN(timestamp) ? 0 : timestamp;
}

export function useFileBrowser() {
  const configId = ref<null | string>(null);
  const currentPrefix = ref('');
  const operation = useSessionOperation();
  watch([configId, currentPrefix], operation.changeTarget, { flush: 'sync' });
  const objects = ref<FileObject[]>([]);
  const loading = ref(false);
  const loadFailed = ref(false);
  const errorMessage = ref('');
  const uploading = ref(0);
  const uploadVisibility = ref<InfraFileApi.FileVisibility>('private');
  const downloadController = new AbortController();
  const viewMode = ref<ViewMode>('list');
  const sortBy = ref<'modified' | 'name' | 'size'>('name');
  const selectedKeys = ref<string[]>([]);
  const configList = ref<FileConfigSimple[]>([]);
  const selectedConfigId = ref<'' | string>('');
  const searchKeyword = ref('');
  const isTruncated = ref(false);
  const nextMarker = ref('');
  const searchPage = ref(1);
  const searchTotal = ref(0);
  const activeSearchKeyword = ref('');
  const loadingMore = ref(false);
  const loadMoreError = ref('');
  let request: AbortController | undefined;
  let moreRequest: AbortController | undefined;
  onScopeDispose(() => {
    if (request !== undefined) {
      request.abort();
      request = undefined;
    }
    if (moreRequest !== undefined) {
      moreRequest.abort();
      moreRequest = undefined;
    }
    downloadController.abort();
  });

  const breadcrumbs = computed<BreadcrumbItem[]>(() => {
    const parts = currentPrefix.value.split('/').filter(Boolean);
    const crumbs: BreadcrumbItem[] = [
      { name: $t('utils.fileBrowser.root'), prefix: '' },
    ];
    let accumulated = '';

    for (const part of parts) {
      accumulated += `${part}/`;
      crumbs.push({ name: part, prefix: accumulated });
    }

    return crumbs;
  });

  const hasConfig = computed(() => configId.value !== null);
  const hasMore = computed(() =>
    activeSearchKeyword.value.length > 0
      ? objects.value.length < searchTotal.value
      : isTruncated.value,
  );
  const selectedCount = computed(() => selectedKeys.value.length);
  const selectedConfig = computed(() =>
    configList.value.find((item) => item.id === configId.value),
  );
  const sortedObjects = computed(() =>
    objects.value.toSorted((left, right) => {
      const directories =
        Number(Boolean(right.isDirectory)) - Number(Boolean(left.isDirectory));
      if (directories) return directories;
      if (sortBy.value === 'size') return (right.size ?? 0) - (left.size ?? 0);
      if (sortBy.value === 'modified') {
        return (
          parseModifiedTime(right.lastModified) -
          parseModifiedTime(left.lastModified)
        );
      }
      return left.name.localeCompare(right.name, undefined, { numeric: true });
    }),
  );

  function mapSearchItem(item: InfraFileApi.FileRespVO): FileObject {
    return {
      isDirectory: false,
      key: item.path,
      lastModified: item.createTime,
      name: item.name,
      size: item.size,
      type: item.type,
      url: item.url,
      visibility: item.visibility,
    };
  }

  function resetPagination() {
    if (moreRequest !== undefined) {
      moreRequest.abort();
      moreRequest = undefined;
    }
    loadingMore.value = false;
    loadMoreError.value = '';
    isTruncated.value = false;
    nextMarker.value = '';
    searchPage.value = 1;
    searchTotal.value = 0;
    activeSearchKeyword.value = '';
  }

  function startQuery() {
    if (request !== undefined) {
      request.abort();
    }
    resetPagination();
    request = new AbortController();
    loading.value = true;
    loadFailed.value = false;
    errorMessage.value = '';
    return request;
  }

  function report(error: unknown) {
    loadFailed.value = true;
    errorMessage.value = takeErrorMessage(
      error,
      $t('utils.fileBrowser.loadFailed'),
    );
  }

  async function loadConfigList() {
    const previousId = selectedConfigId.value;
    const controller = startQuery();
    try {
      const configs = await getSimpleFileConfigList({
        signal: controller.signal,
        errorMessageMode: 'form',
      });
      if (controller.signal.aborted) return;
      configList.value = configs;
      if (previousId !== '') {
        const matched = configs.find((item) => item.id === previousId);
        if (matched === undefined) {
          configId.value = null;
          selectedConfigId.value = '';
          currentPrefix.value = '';
          objects.value = [];
          selectedKeys.value = [];
          resetPagination();
          loadFailed.value = true;
          errorMessage.value = $t('utils.fileBrowser.invalidConfig');
          return;
        }
        await selectConfig(matched.id);
        return;
      }
      const masterConfig = configs.find((item) => item.master);
      if (masterConfig === undefined) {
        configId.value = null;
        selectedConfigId.value = '';
        currentPrefix.value = '';
        objects.value = [];
        selectedKeys.value = [];
        resetPagination();
      } else {
        await selectConfig(masterConfig.id);
      }
    } catch (error) {
      if (!controller.signal.aborted) report(error);
    } finally {
      if (request === controller) loading.value = false;
    }
  }

  async function loadObjects(prefix = '', keyword = '') {
    if (!configId.value) {
      return;
    }

    const controller = startQuery();
    const id = configId.value;
    currentPrefix.value = prefix;
    searchKeyword.value = keyword;
    selectedKeys.value = [];
    objects.value = [];
    const options = {
      signal: controller.signal,
      errorMessageMode: 'form' as const,
    };
    try {
      if (keyword) {
        const result = await searchFiles(
          {
            configId: id,
            keyword,
            page: 1,
            pageSize: 100,
            prefix,
            searchMode: 'fuzzy',
          },
          options,
        );
        if (controller.signal.aborted) return;
        objects.value = result.items.map((item) => mapSearchItem(item));
        activeSearchKeyword.value = keyword;
        searchPage.value = 1;
        searchTotal.value = result.total;
        isTruncated.value = false;
        nextMarker.value = '';
      } else {
        const result = await listObjects({ configId: id, prefix }, options);
        if (controller.signal.aborted) return;
        const parsed = parseListObjectsResult(result);
        objects.value = parsed.objects;
        isTruncated.value = parsed.isTruncated;
        nextMarker.value = parsed.nextMarker;
        activeSearchKeyword.value = '';
        searchPage.value = 1;
        searchTotal.value = 0;
      }
    } catch (error) {
      if (!controller.signal.aborted) report(error);
    } finally {
      if (request === controller) loading.value = false;
    }
  }

  async function loadMore() {
    if (
      !configId.value ||
      loading.value ||
      loadingMore.value ||
      !hasMore.value
    ) {
      return;
    }

    const id = configId.value;
    const prefix = currentPrefix.value;
    const keyword = activeSearchKeyword.value;
    if (moreRequest !== undefined) {
      moreRequest.abort();
    }
    const controller = new AbortController();
    moreRequest = controller;
    loadingMore.value = true;
    loadMoreError.value = '';
    const options = {
      signal: controller.signal,
      errorMessageMode: 'form' as const,
    };
    try {
      if (keyword.length > 0) {
        const nextPage = searchPage.value + 1;
        const result = await searchFiles(
          {
            configId: id,
            keyword,
            page: nextPage,
            pageSize: 100,
            prefix,
            searchMode: 'fuzzy',
          },
          options,
        );
        if (controller.signal.aborted) return;
        const existingKeys = new Set(objects.value.map((item) => item.key));
        const appended = result.items
          .map((item) => mapSearchItem(item))
          .filter((item) => !existingKeys.has(item.key));
        objects.value = [...objects.value, ...appended];
        searchPage.value = nextPage;
        searchTotal.value =
          result.items.length === 0 ? objects.value.length : result.total;
      } else {
        const marker = nextMarker.value;
        if (marker.trim().length === 0) {
          throw new TypeError('目录对象清单已截断但缺少续页游标');
        }
        const result = await listObjects(
          { configId: id, marker, prefix },
          options,
        );
        if (controller.signal.aborted) return;
        const parsed = parseListObjectsResult(result);
        const existingKeys = new Set(objects.value.map((item) => item.key));
        const appended = parsed.objects.filter(
          (item) => !existingKeys.has(item.key),
        );
        objects.value = [...objects.value, ...appended];
        isTruncated.value = parsed.isTruncated;
        nextMarker.value = parsed.nextMarker;
      }
    } catch (error) {
      if (!controller.signal.aborted) {
        loadMoreError.value = takeErrorMessage(
          error,
          $t('utils.fileBrowser.loadFailed'),
        );
      }
    } finally {
      if (moreRequest === controller) {
        moreRequest = undefined;
        loadingMore.value = false;
      }
    }
  }

  async function selectConfig(id: string) {
    configId.value = id;
    selectedConfigId.value = id;
    currentPrefix.value = '';
    await loadObjects('');
  }

  async function handleConfigChange(value: '' | string) {
    selectedConfigId.value = value;
    if (value === '') {
      configId.value = null;
      currentPrefix.value = '';
      objects.value = [];
      selectedKeys.value = [];
      resetPagination();
    } else {
      await selectConfig(value);
    }
  }

  async function navigateTo(prefix: string) {
    await loadObjects(prefix);
  }

  async function goUp() {
    const parts = currentPrefix.value.split('/').filter(Boolean);
    parts.pop();
    await loadObjects(parts.length > 0 ? `${parts.join('/')}/` : '');
  }

  async function openItem(item: FileObject) {
    if (item.isDirectory) {
      await navigateTo(item.key);
    }
  }

  async function refresh() {
    if (!hasConfig.value) {
      await loadConfigList();
      return;
    }
    if (searchKeyword.value.trim()) {
      await handleSearch(searchKeyword.value);
      return;
    }

    await loadObjects(currentPrefix.value);
  }

  async function writeInDirectory(write: (id: string) => Promise<unknown>) {
    const current = operation.bindTarget();
    const id = configId.value;
    if (!id || !current()) return false;
    await write(id);
    if (!current()) return false;
    await refresh();
    return current();
  }

  async function handleCreateDirectory(folderName: string) {
    if (!folderName) return false;
    const directoryPath = `${currentPrefix.value}${folderName}/`;
    return writeInDirectory((id) =>
      createDirectory({ configId: id, directoryPath }, operation.config),
    );
  }

  async function handleUploadFile(file: File) {
    if (!configId.value) {
      throw new Error($t('utils.fileBrowser.selectStorage'));
    }
    const directory = currentPrefix.value;
    uploading.value++;
    try {
      return await writeInDirectory((id) =>
        uploadFile(
          file,
          uploadVisibility.value,
          directory === '' ? undefined : directory,
          id,
          operation.config,
        ),
      );
    } finally {
      uploading.value--;
    }
  }

  function handleDeleteItem(key: string) {
    return writeInDirectory((id) => deleteByKey(id, key, operation.config));
  }

  async function handleDeleteBatch(keys: string[]) {
    if (
      keys.length === 0 ||
      keys.length !== selectedKeys.value.length ||
      !keys.every(
        (key) =>
          selectedKeys.value.includes(key) &&
          objects.value.some((item) => item.key === key),
      )
    )
      return false;
    return writeInDirectory((id) => deleteByKeys(id, keys, operation.config));
  }

  function toggleSelect(key: string) {
    const index = selectedKeys.value.indexOf(key);
    if (index === -1) {
      selectedKeys.value.push(key);
    } else {
      selectedKeys.value.splice(index, 1);
    }
  }

  function toggleSelectAll() {
    selectedKeys.value =
      selectedKeys.value.length === objects.value.length
        ? []
        : objects.value.map((item) => item.key);
  }

  async function handleDownloadItem(item: FileObject) {
    if (!item.url) {
      return;
    }
    const url = await resolveFileUrl(item.url, downloadController.signal);
    triggerDownload(url, item.name);
  }

  async function handleRenameItem(oldKey: string, newName: string) {
    if (!newName) return false;
    return writeInDirectory((id) =>
      renameFile({ configId: id, newName, oldKey }, operation.config),
    );
  }

  async function handleSearch(keyword: string) {
    await loadObjects(currentPrefix.value, keyword.trim());
  }

  async function clearSearch() {
    searchKeyword.value = '';
    await loadObjects(currentPrefix.value);
  }

  return {
    activeSearchKeyword,
    bindDirectory: operation.bindTarget,
    breadcrumbs,
    clearSearch,
    configId,
    configList,
    currentPrefix,
    errorMessage,
    goUp,
    handleConfigChange,
    handleCreateDirectory,
    handleDeleteBatch,
    handleDeleteItem,
    handleDownloadItem,
    handleRenameItem,
    handleSearch,
    handleUploadFile,
    hasConfig,
    hasMore,
    isTruncated,
    loadConfigList,
    loadFailed,
    loadMore,
    loadMoreError,
    loadObjects,
    loading,
    loadingMore,
    navigateTo,
    nextMarker,
    objects,
    openItem,
    refresh,
    searchKeyword,
    searchPage,
    searchTotal,
    selectedConfig,
    selectConfig,
    selectedConfigId,
    selectedCount,
    selectedKeys,
    sortBy,
    sortedObjects,
    toggleSelect,
    toggleSelectAll,
    uploading,
    uploadVisibility,
    viewMode,
  };
}
