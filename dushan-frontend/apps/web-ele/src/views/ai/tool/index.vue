<script lang="ts" setup>
import type { VxeTableGridOptions } from '#/adapter/vxe-table';
import type { AiToolApi } from '#/api/ai/tool';

import {
  computed,
  h,
  nextTick,
  onMounted,
  onScopeDispose,
  ref,
  shallowRef,
} from 'vue';

import { useAccess } from '@vben/access';
import { confirm, Page } from '@vben/common-ui';

import {
  ElAlert,
  ElButton,
  ElCheckbox,
  ElCollapse,
  ElCollapseItem,
  ElMessage,
  ElTag,
  ElTree,
} from 'element-plus';

import { TableAction, useVbenVxeGrid } from '#/adapter/vxe-table';
import { getCatalog, saveCatalog } from '#/api/ai/tool';
import { BusinessError } from '#/api/business-error';
import { DictTag, useDescription } from '#/components';
import { DICT_TYPE } from '#/constants/dict-types';
import { $t } from '#/locales';
import { useSessionOperation } from '#/services/session/operation';

import {
  createDraft,
  fieldLabel,
  includesField,
  initialGrant,
  matchesRoute,
  moduleLabel,
  policy,
  reason,
  recommended,
  review,
  routeName,
  useGridColumns,
  useGridFormSchema,
  validGrant,
} from './data';
import RiskConfirm from './modules/risk-confirm.vue';

defineOptions({ name: 'AiTool' });
type Route = AiToolApi.Route;
type Grant = AiToolApi.Grant;
const session = useSessionOperation();
const { hasAccessByRoles, hasAccessByCodes } = useAccess();
const allowed = computed(
  () =>
    hasAccessByRoles(['super_admin']) && hasAccessByCodes(['ai:tool:query']),
);
const catalog = shallowRef<AiToolApi.Catalog>();
const draft = ref(new Map<string, Grant>());
const previous = ref<Grant[]>();
const moduleName = ref('');
const busy = ref(false);
const conflict = ref(false);
const loading = ref(false);
const reviewing = ref(false);
const dialog = ref<InstanceType<typeof RiskConfirm>>();
const controller = new AbortController();
onScopeDispose(() => controller.abort());
const config = { ...session.config, signal: controller.signal };
const editable = computed(
  () =>
    allowed.value &&
    hasAccessByCodes(['ai:tool:update']) &&
    !conflict.value &&
    !busy.value &&
    !loading.value,
);
const grants = computed(() => [...draft.value.values()]);
const summary = computed(
  () => catalog.value && review(catalog.value, grants.value),
);
const replacement = computed(
  () =>
    catalog.value &&
    previous.value &&
    review({ ...catalog.value, grants: previous.value }, grants.value),
);
const routes = computed(() => catalog.value!.routes);
const stale = computed(() =>
  catalog.value!.grants.filter(
    (g) =>
      !routes.value.some((r) => r.routeKey === g.routeKey && validGrant(r, g)),
  ),
);
const inactive = (row: Route) =>
  catalog.value!.mode === 'read_only' &&
  row.effect === 'write' &&
  draft.value.has(row.routeKey);
const tree = computed(() => [
  {
    name: '',
    label: $t('ai.allModules') + ' (' + routes.value.length + ')',
    children: [...new Set(routes.value.map((r) => r.module))].map((name) => {
      const items = routes.value.filter((r) => r.module === name);
      return {
        name,
        label:
          moduleLabel(name) +
          ' (' +
          items.filter((r) => draft.value.has(r.routeKey)).length +
          '/' +
          items.length +
          ')',
      };
    }),
  },
]);
const [Grid, grid] = useVbenVxeGrid<Route>({
  formOptions: {
    schema: useGridFormSchema(),
    wrapperClass: 'grid-cols-1 lg:grid-cols-2',
    showCollapseButton: false,
  },
  gridOptions: {
    columns: useGridColumns(),
    height: 'auto',
    keepSource: true,
    rowConfig: { keyField: 'routeKey' },
    pagerConfig: { enabled: false },
    toolbarConfig: { refresh: false, search: true },
    virtualYConfig: { enabled: false },
    proxyConfig: {
      ajax: {
        query: async (_, filters) =>
          routes.value.filter(
            (row) =>
              (!moduleName.value || row.module === moduleName.value) &&
              (!filters.keyword || matchesRoute(row, filters.keyword)),
          ),
      },
    },
  } as VxeTableGridOptions<Route>,
});
function selectModule(node: { name: string }) {
  moduleName.value = node.name;
  void grid.query();
}
function replace(grants: Grant[]) {
  draft.value = createDraft(grants);
}
async function load() {
  if (!allowed.value || !session.isCurrent() || loading.value) return;
  if (
    summary.value?.changes.length &&
    !(await confirm({ content: $t('ai.discard') }).then(
      () => true,
      () => false,
    ))
  )
    return;
  loading.value = true;
  try {
    const data = await getCatalog(config);
    if (!session.isCurrent()) return;
    const refresh = !!catalog.value;
    catalog.value = data;
    replace(data.grants.filter((g) => !stale.value.includes(g)));
    previous.value = undefined;
    moduleName.value = '';
    conflict.value = false;
    if (refresh) await grid.query();
  } finally {
    loading.value = false;
  }
}
onMounted(load);
function toggle(row: Route, checked: boolean) {
  if (!editable.value || row.advice === 'locked') return;
  if (checked) {
    if (row.advice === 'not_recommended' || !row.evaluated)
      ElMessage.warning({
        message: [
          row.routeKey,
          reason(row),
          policy(row),
          $t('ai.riskExplain'),
        ].join(' · '),
        duration: 7500,
        showClose: true,
      });
    draft.value.set(row.routeKey, initialGrant(row));
  } else draft.value.delete(row.routeKey);
}
function field(row: Route, name: string, checked: boolean) {
  if (!editable.value) return;
  const grant = draft.value.get(row.routeKey)!;
  grant.resultFields = checked
    ? [...grant.resultFields, name]
    : grant.resultFields.filter((f) => f !== name);
}
const [Descriptions] = useDescription({
  componentProps: {
    bordered: true,
    column: 1,
    labelStyle: { width: '120px' },
  },
});
function useDetailSchema(changes: ReturnType<typeof review>['changes']) {
  return changes.map((item) => ({
    label:
      item.write && item.kind === 'remove'
        ? `${$t('ai.remove')} ${$t('ai.writeRemoved')}`
        : $t(`ai.${item.kind}`),
    content: () => h('code', { class: 'block' }, item.key),
  }));
}
function setDraft(next: Grant[]) {
  previous.value = grants.value;
  replace(next);
}
function undo() {
  replace(previous.value!);
  previous.value = undefined;
}
async function save(acknowledged: string[]) {
  if (!editable.value || !session.isCurrent()) return;
  const { catalogHash, version, grants, risks } = summary.value!;
  if (
    acknowledged.length !== risks.length ||
    risks.some((row) => !acknowledged.includes(row.routeKey))
  )
    return;
  busy.value = true;
  try {
    await saveCatalog({ catalogHash, version, grants, acknowledged }, config);
    if (!session.isCurrent()) return;
    catalog.value = { ...catalog.value!, grants, version: version + 1 };
    replace(grants);
    previous.value = undefined;
    ElMessage.success($t('ai.saved'));
  } catch (error) {
    if (
      error instanceof BusinessError &&
      ![1_009_003_005, 1_009_006_002].includes(error.code)
    )
      throw error;
    conflict.value = true;
    return;
  } finally {
    busy.value = false;
    await nextTick();
    await dialog.value?.close();
  }
  await load();
}
</script>

<template>
  <Page auto-content-height>
    <ElAlert
      v-if="!allowed"
      :title="$t('ai.denied')"
      type="warning"
      :closable="false"
    />
    <div
      v-else-if="catalog && summary"
      v-loading="loading"
      :inert="reviewing"
      class="flex h-full min-w-0 flex-col gap-3"
    >
      <RiskConfirm
        @open-change="reviewing = $event"
        ref="dialog"
        :draft="summary"
        :busy="busy"
        @save="save"
      />
      <section
        class="bg-card flex flex-wrap items-center gap-x-5 gap-y-2 rounded-lg px-4 py-3"
      >
        <span class="flex items-center gap-2 font-medium">
          {{ $t('ai.mode') }}
          <DictTag :type="DICT_TYPE.AI_MODE" :value="catalog.mode" />
        </span>
        <span>{{ $t('ai.selected', [grants.length, routes.length]) }}</span>
        <span>{{
          $t('ai.inactiveCount', [routes.filter(inactive).length])
        }}</span>
        <span>{{ $t('ai.changedDefinitions', [stale.length]) }}</span>
        <span class="text-primary">{{
          $t('ai.diff', [summary.changes.length])
        }}</span>
        <ElButton class="ml-auto" :disabled="busy" @click="load">
          {{ $t('ai.refresh') }}
        </ElButton>
        <p class="text-muted-foreground w-full text-xs">
          {{ $t('ai.scopeHint') }}
        </p>
      </section>
      <ElAlert
        v-if="conflict"
        :title="$t('ai.conflict')"
        type="error"
        :closable="false"
      />
      <ElAlert
        v-if="stale.length > 0"
        :title="$t('ai.stale')"
        type="warning"
        :description="stale.map((g) => g.routeKey).join(', ')"
        :closable="false"
      />
      <div
        v-if="replacement"
        class="bg-card max-h-36 overflow-y-auto rounded-lg p-3 text-sm"
      >
        <ElButton size="small" :disabled="!editable" @click="undo">
          {{ $t('ai.undo') }}
        </ElButton>
        {{ $t('ai.diff', [replacement.changes.length]) }}
        <Descriptions
          class="mt-2"
          :schema="useDetailSchema(replacement.changes)"
        />
      </div>
      <div class="flex min-h-0 flex-1 flex-col gap-3 md:flex-row">
        <aside
          class="bg-card max-h-24 w-full shrink-0 overflow-auto md:h-full md:max-h-full md:w-40 xl:w-48 rounded-lg p-2"
        >
          <ElTree
            :key="catalog.version"
            :data="tree"
            :indent="8"
            class="[--el-tree-node-content-height:auto]!"
            default-expand-all
            highlight-current
            node-key="name"
            :expand-on-click-node="false"
            @node-click="selectModule"
          >
            <template #default="{ node }">
              <span
                class="min-w-0 py-1 text-sm leading-5 wrap-anywhere whitespace-normal"
              >
                {{ node.label }}
              </span>
            </template>
          </ElTree>
        </aside>
        <div class="min-h-0 min-w-0 flex-1">
          <Grid>
            <template #toolbar-tools>
              <TableAction
                class="flex-wrap"
                :actions="[
                  {
                    auth: ['ai:tool:update'],
                    label: $t('ai.recommend'),
                    disabled: !editable,
                    onClick: () => setDraft(recommended(routes)),
                  },
                  {
                    auth: ['ai:tool:update'],
                    label: $t('ai.clear'),
                    disabled: !editable || grants.length === 0,
                    onClick: () => setDraft([]),
                  },
                  {
                    auth: ['ai:tool:update'],
                    type: 'primary',
                    label: $t('ai.save'),
                    disabled: !editable || summary.changes.length === 0,
                    onClick: () => dialog?.open(),
                  },
                ]"
              />
            </template>
            <template #allow="{ row }">
              <ElCheckbox
                :aria-label="routeName(row)"
                :model-value="draft.has(row.routeKey)"
                :disabled="!editable || row.advice === 'locked'"
                @change="toggle(row, $event === true)"
              />
            </template>
            <template #route="{ row }">
              <div class="space-y-1 py-2 wrap-anywhere whitespace-normal">
                <span class="font-medium">{{ routeName(row) }}</span>
                <div class="font-mono text-xs">{{ row.routeKey }}</div>
                <div class="text-muted-foreground text-xs">
                  {{ policy(row) }}
                </div>
              </div>
            </template>
            <template #effect="{ row }">
              <DictTag :type="DICT_TYPE.AI_TOOL_EFFECT" :value="row.effect" />
              <div
                v-if="inactive(row)"
                class="mt-1 text-xs whitespace-normal text-warning"
              >
                {{ $t('ai.inactive') }}
              </div>
            </template>
            <template #advice="{ row }">
              <div class="space-y-1 py-2 wrap-anywhere whitespace-normal">
                <DictTag :type="DICT_TYPE.AI_TOOL_ADVICE" :value="row.advice" />
                <ElTag class="ml-1" v-if="!row.evaluated" type="warning">
                  {{ $t('ai.unassessed') }}
                </ElTag>
                <p v-if="reason(row)" class="text-xs leading-5">
                  {{ reason(row) }}
                </p>
              </div>
            </template>
            <template #details="{ row }">
              <div
                class="bg-muted/40 space-y-2 p-4 text-left wrap-anywhere whitespace-normal"
              >
                <p>{{ policy(row) }}</p>
                <ElCollapse>
                  <ElCollapseItem :title="$t('ai.params')">
                    <pre class="whitespace-pre-wrap">{{
                      JSON.stringify(row.parameterSchema, null, 2)
                    }}</pre>
                  </ElCollapseItem>
                </ElCollapse>
                <span class="font-medium">{{ $t('ai.fields') }}</span>
                <div class="flex flex-wrap gap-x-4">
                  <ElCheckbox
                    v-for="name in row.selectableFields"
                    :key="name"
                    :model-value="
                      draft.has(row.routeKey)
                        ? draft.get(row.routeKey)!.resultFields.includes(name)
                        : row.initialFields.includes(name)
                    "
                    :disabled="
                      !editable ||
                      !draft.has(row.routeKey) ||
                      (draft.get(row.routeKey)!.resultFields.length === 1 &&
                        draft.get(row.routeKey)!.resultFields.includes(name))
                    "
                    @change="field(row, name, $event === true)"
                  >
                    {{ fieldLabel(name) }}
                    <span
                      v-if="includesField(row.freeTextFields, name)"
                      class="text-warning"
                    >
                      {{ $t('ai.freeText') }}
                    </span>
                  </ElCheckbox>
                </div>
                <p v-if="row.sensitiveFields.length > 0">
                  {{ $t('ai.sensitive') }} ·
                  {{ row.sensitiveFields.join(', ') }}
                </p>
              </div>
            </template>
          </Grid>
        </div>
      </div>
    </div>
    <div v-else v-loading="loading" class="h-full">
      <ElButton v-if="!loading" @click="load">{{ $t('ai.refresh') }}</ElButton>
    </div>
  </Page>
</template>
