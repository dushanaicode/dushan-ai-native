<script lang="ts" setup>
import type { BatchField, Draft } from '../sku';

import type { Property } from '#/api/product/property';
import type { Sku } from '#/api/product/spu';

import { computed, ref } from 'vue';

import {
  ElAlert,
  ElButton,
  ElCheckbox,
  ElCheckboxGroup,
  ElImage,
  ElInput,
  ElRadioButton,
  ElRadioGroup,
  ElTable,
  ElTableColumn,
} from 'element-plus';

import { TableAction } from '#/adapter/vxe-table';
import { $t } from '#/locales';
import { useSessionOperation } from '#/services/session/operation';

import Images from '../../modules/images.vue';
import { confirmed } from '../../operation';
import {
  applyBatch,
  available,
  countRows,
  dimensionsOf,
  displayPrice,
  draft,
  emptyRow,
  generate,
  priceFields,
  specKey,
  toSkus,
} from '../sku';
import Picker from './picker.vue';

const props = defineProps<{ readonly: boolean; skus: Sku[] }>();
const { isCurrent } = useSessionOperation();
const rows = ref<Draft[]>(
  props.skus.length > 0 ? props.skus.map((sku) => draft(sku)) : [emptyRow([])],
);
const dimensions = ref(dimensionsOf(props.skus));
const multi = ref(dimensions.value.length > 0);
const count = computed(() => countRows(dimensions.value));
const selection = computed(() =>
  JSON.stringify(dimensions.value.map((item) => [item.id, item.selected])),
);
const generated = ref(selection.value);
const batchFields: BatchField[] = [...priceFields, 'stock'];
const fields = ref<BatchField[]>([]);
const values = ref({ price: '', marketPrice: '', costPrice: '', stock: '' });
const selected = computed(
  () => rows.value.filter((row) => row.selected).length,
);
const problem = ref('');
const busy = ref(false);
function describe(row: Draft) {
  return row.specs.length > 0
    ? row.specs
        .map((item) => `${item.propertyName} · ${item.valueName}`)
        .join(' / ')
    : $t('product.single');
}
function add(item: Property) {
  problem.value = '';
  const dimension = dimensions.value.find((entry) => entry.id === item.id);
  if (dimension) dimension.values = item.values;
  else if (dimensions.value.length < 3)
    dimensions.value.push({
      id: item.id,
      name: item.name,
      values: item.values,
      selected: [],
    });
  else problem.value = $t('product.limit');
}
async function acceptLoss(removed: Draft[]) {
  if (removed.length === 0) return true;
  if (removed.some((item) => item.reservedStock > 0))
    throw new RangeError($t('product.reservedRemoval'));
  return (
    (await confirmed(
      $t('product.loss', [
        removed.length,
        removed.map((item) => describe(item)).join('、'),
      ]),
    )) && isCurrent()
  );
}
async function change(action: 'generate' | 'mode' | 'remove', row?: Draft) {
  if (busy.value || props.readonly || !isCurrent()) return;
  problem.value = '';
  if (rows.value.some((item) => item.uploadBlocked)) {
    problem.value = $t('product.uploadBlocked');
    return;
  }
  busy.value = true;
  try {
    if (action === 'remove') {
      if (row && rows.value.length > 1 && (await acceptLoss([row])))
        rows.value = rows.value.filter((item) => item !== row);
      return;
    }
    if (action === 'mode') {
      const filled = rows.value.filter(
        (item) =>
          item.id !== null ||
          item.specs.length > 0 ||
          item.image !== undefined ||
          item.barcode !== '' ||
          batchFields.some((field) => item[field] !== ''),
      );
      if (!(await acceptLoss(filled))) return;
      multi.value = !multi.value;
      dimensions.value = [];
      rows.value = multi.value ? [] : generate([], [], props.skus);
    } else {
      if (dimensions.value.length === 0)
        throw new RangeError($t('product.selectValues'));
      const next = generate(dimensions.value, rows.value, props.skus);
      const keys = new Set(next.map((item) => specKey(item.specs)));
      if (
        !(await acceptLoss(
          rows.value.filter((item) => !keys.has(specKey(item.specs))),
        ))
      )
        return;
      rows.value = next;
    }
    generated.value = selection.value;
  } catch (error) {
    if (!(error instanceof RangeError)) throw error;
    problem.value = error.message;
  } finally {
    busy.value = false;
  }
}
function fill() {
  problem.value = '';
  try {
    applyBatch(rows.value, fields.value, values.value);
  } catch (error) {
    if (!(error instanceof RangeError)) throw error;
    problem.value = error.message;
  }
}
function collect() {
  if (
    busy.value ||
    generated.value !== selection.value ||
    (multi.value && dimensions.value.length === 0)
  )
    throw new RangeError($t('product.regenerate'));
  return toSkus(rows.value);
}
defineExpose({ collect });
</script>

<template>
  <div class="min-w-0 space-y-3" :inert="busy">
    <template v-if="!readonly">
      <div class="flex flex-wrap items-center gap-3">
        <ElRadioGroup :model-value="multi" @update:model-value="change('mode')">
          <ElRadioButton :value="false">
            {{ $t('product.single') }}
          </ElRadioButton>
          <ElRadioButton :value="true">{{ $t('product.multi') }}</ElRadioButton>
        </ElRadioGroup>
        <template v-if="multi">
          <div class="w-64"><Picker kind="property" @choose="add" /></div>
          <span class="text-muted-foreground">{{
            $t('product.reselect')
          }}</span>
        </template>
      </div>
      <template v-if="multi">
        <div
          v-for="(item, index) in dimensions"
          :key="item.id"
          class="flex flex-wrap items-start gap-3"
        >
          <span class="max-w-40 break-all py-1 font-medium">{{
            item.name
          }}</span>
          <ElCheckboxGroup v-model="item.selected" class="min-w-48 flex-1">
            <ElCheckbox
              v-for="option in item.values"
              :key="option.id"
              :value="option.id"
            >
              <span
                class="inline-block max-w-48 truncate align-middle"
                :title="option.name"
              >
                {{ option.name }}
              </span>
            </ElCheckbox>
          </ElCheckboxGroup>
          <TableAction
            :actions="[
              {
                type: 'text',
                danger: true,
                label: $t('product.remove'),
                onClick: () => {
                  dimensions.splice(index, 1);
                },
              },
            ]"
          />
        </div>
        <div class="flex flex-wrap items-center gap-3">
          <span>{{
            $t('product.expected', [dimensions.length > 0 ? count : 0])
          }}</span>
          <ElButton
            :disabled="dimensions.length === 0 || !count || count > 100"
            type="primary"
            plain
            @click="change('generate')"
          >
            {{ $t('product.generate') }}
          </ElButton>
          <span v-if="count > 100" class="text-destructive">{{
            $t('product.limit')
          }}</span>
          <span
            v-else-if="generated !== selection"
            class="text-muted-foreground"
          >
            {{ $t('product.regenerate') }}
          </span>
        </div>
        <div v-if="rows.length > 0" class="space-y-2 rounded-md border p-3">
          <div class="flex flex-wrap items-center gap-3">
            <span class="font-medium">{{ $t('product.batch') }}</span>
            <span class="text-muted-foreground">{{
              $t('product.batchHint')
            }}</span>
          </div>
          <div class="flex flex-wrap items-end gap-3">
            <div v-for="field in batchFields" :key="field" class="w-40">
              <ElCheckboxGroup v-model="fields">
                <ElCheckbox :value="field">
                  {{ $t(`product.${field}`) }}
                </ElCheckbox>
              </ElCheckboxGroup>
              <ElInput
                v-model="values[field]"
                :disabled="!fields.includes(field)"
                :placeholder="
                  field === 'marketPrice' || field === 'costPrice'
                    ? $t('product.clearPrice')
                    : ''
                "
                :aria-label="$t('product.batch') + $t(`product.${field}`)"
              />
            </div>
            <TableAction
              :actions="[
                {
                  disabled: fields.length === 0 || !selected,
                  type: 'primary',
                  label: $t('product.apply', [selected]),
                  onClick: fill,
                },
              ]"
            />
          </div>
        </div>
      </template>
      <ElAlert
        v-if="problem"
        class="mb-3!"
        :title="problem"
        type="warning"
        :closable="false"
      />
    </template>
    <ElTable
      :data="rows"
      :row-key="(row: Draft) => specKey(row.specs)"
      border
      :empty-text="$t('product.empty')"
      max-height="490"
    >
      <ElTableColumn type="index" width="52" />
      <ElTableColumn v-if="multi && !readonly" width="48">
        <template #header>
          <ElCheckbox
            :aria-label="$t('product.selectAll')"
            :model-value="selected > 0 && selected === rows.length"
            :indeterminate="selected > 0 && selected < rows.length"
            @change="
              (value) => rows.forEach((row) => (row.selected = Boolean(value)))
            "
          />
        </template>
        <template #default="{ row, $index }">
          <ElCheckbox
            v-model="row.selected"
            :aria-label="$t('product.selectRow', [$index + 1])"
          />
        </template>
      </ElTableColumn>
      <ElTableColumn
        v-if="readonly"
        prop="id"
        :label="$t('product.skuId')"
        min-width="194"
      />
      <ElTableColumn v-if="multi" :label="$t('product.specs')" min-width="155">
        <template #default="{ row }">
          <span class="break-all">{{ describe(row) }}</span>
        </template>
      </ElTableColumn>
      <ElTableColumn :label="$t('product.stock')" min-width="115">
        <template #default="{ row, $index }">
          <template v-if="readonly">{{ row.stock }}</template>
          <ElInput
            v-else
            v-model="row.stock"
            :aria-label="`${$index + 1} · ${$t('product.stock')}`"
          />
        </template>
      </ElTableColumn>
      <ElTableColumn
        prop="reservedStock"
        :label="$t('product.reservedStock')"
        min-width="100"
      />
      <ElTableColumn :label="$t('product.availableStock')" min-width="100">
        <template #default="{ row }">
          {{ readonly ? row.availableStock : available(row) }}
        </template>
      </ElTableColumn>
      <ElTableColumn
        v-for="field in [...priceFields, 'barcode']"
        :key="field"
        :label="$t(`product.${field}`)"
        :min-width="field === 'barcode' ? 155 : 134"
      >
        <template #default="{ row, $index }">
          <template v-if="readonly">
            {{ row[field] === '' ? '—' : row[field] }}
          </template>
          <ElInput
            v-else
            v-model="row[field]"
            @blur="
              field !== 'barcode' && (row[field] = displayPrice(row[field]))
            "
            :aria-label="`${$index + 1} · ${$t(`product.${field}`)}`"
          />
        </template>
      </ElTableColumn>
      <ElTableColumn :label="$t('product.image')" min-width="195">
        <template #default="{ row }">
          <template v-if="readonly">
            <ElImage
              v-if="row.image"
              :src="row.image"
              class="size-12"
              fit="cover"
            /><span v-else>—</span>
          </template>
          <Images
            v-else
            v-model="row.image"
            v-model:blocked="row.uploadBlocked"
          />
        </template>
      </ElTableColumn>
      <ElTableColumn
        v-if="multi && !readonly"
        :label="$t('product.actions')"
        width="110"
      >
        <template #default="{ row }">
          <TableAction
            :actions="[
              {
                type: 'text',
                danger: true,
                disabled: rows.length === 1 || row.reservedStock > 0,
                label: $t('product.remove'),
                onClick: () => change('remove', row),
              },
            ]"
          />
        </template>
      </ElTableColumn>
    </ElTable>
  </div>
</template>
