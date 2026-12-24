<script lang="ts" setup>
import type { Brand } from '#/api/product/brand';
import type { Category } from '#/api/product/category';
import type { Property, PropertyEdit } from '#/api/product/property';
import type { SwitchStatusValue } from '#/constants/status';

import { nextTick, ref, shallowRef } from 'vue';

import { useVbenModal } from '@vben/common-ui';

import { ElAlert, ElButton, ElInput } from 'element-plus';

import { useVbenForm } from '#/adapter/form';
import { TableAction } from '#/adapter/vxe-table';
import { createBrand, updateBrand } from '#/api/product/brand';
import { createCategory, updateCategory } from '#/api/product/category';
import { createProperty, updateProperty } from '#/api/product/property';
import { SwitchStatus } from '#/constants/status';
import { $t } from '#/locales';

import { nameField, sortField, statusOptions } from '../fields';
import { confirmed, useProductOperation } from '../operation';
import Images from './images.vue';

type Target =
  | { kind: 'brand'; row?: Brand }
  | { kind: 'category'; parentId: string; parentName: string; row?: Category }
  | { kind: 'property'; row?: Property };
const emit = defineEmits<{ refresh: [] }>();
const { can, save, changeTarget, bindTarget, blocked, problem } =
  useProductOperation();
const target = shallowRef<Target>();
const values = ref<PropertyEdit['values']>([]);
const picture = ref<string>();
const uploading = ref(false);
const [Form, form] = useVbenForm({
  commonConfig: { labelWidth: 124, componentProps: { class: 'w-full' } },
  schema: [],
  showDefaultActions: false,
});
function permissions(item: Target) {
  const prefix = 'product:' + item.kind + ':';
  return [prefix + 'query', prefix + (item.row ? 'update' : 'create')];
}
async function remove(index: number) {
  const active = bindTarget();
  const item = values.value[index]!;
  if (
    (await confirmed($t('product.confirmRemove', [item.name]))) &&
    active() &&
    item === values.value[index] &&
    values.value.length > 1
  )
    values.value.splice(index, 1);
}
const [Modal, modal] = useVbenModal({
  confirmDisabled: true,
  async onOpenChange(open) {
    changeTarget();
    const active = bindTarget();
    modal.setState({ confirmDisabled: true });
    if (!open || !active()) return;
    const item = modal.getData<Target>();
    target.value = item;
    if (!can(...permissions(item))) {
      problem.value = $t('product.denied');
      return;
    }
    const schema = [nameField(64)];
    if (item.kind === 'property') {
      values.value = item.row
        ? item.row.values.map(({ id, name }) => ({ id, name }))
        : [{ id: null, name: '' }];
    } else {
      schema.push(sortField(), {
        component: 'RadioGroup',
        fieldName: 'status',
        label: $t('product.status'),
        componentProps: { options: statusOptions(), isButton: true },
        defaultValue: SwitchStatus.ENABLED,
      });
      const image =
        item.kind === 'category' ? item.row?.imageUrl : item.row?.logoUrl;
      picture.value = image === null ? undefined : image;
    }
    form.setState({ schema });
    await nextTick();
    if (!active()) return;
    await form.resetForm();
    if (!active()) return;
    if (item.row) await form.setValues(item.row);
    if (active()) modal.setState({ confirmDisabled: false });
  },
  async onConfirm() {
    const active = bindTarget();
    const item = target.value;
    if (
      !active() ||
      !item ||
      !can(...permissions(item)) ||
      modal.store.state.confirmDisabled ||
      modal.store.state.submitting
    )
      return;
    modal.lock();
    try {
      const { valid } = await form.validate();
      if (!valid || !active()) return;
      const fields = await form.getValues<{
        name: string;
        sort: number;
        status: SwitchStatusValue;
      }>();
      if (!active()) return;
      if (uploading.value) {
        problem.value = $t('product.uploadBlocked');
        return;
      }
      const name = fields.name.trim();
      const entries = values.value.map(({ id, name }) => ({
        id,
        name: name.trim(),
      }));
      if (item.kind === 'property') {
        const names = new Set<string>();
        for (const [index, entry] of entries.entries()) {
          if (
            !entry.name ||
            [...entry.name].length > 64 ||
            names.has(entry.name)
          ) {
            problem.value = $t('product.valueRule', [index + 1]);
            return;
          }
          names.add(entry.name);
        }
      }
      const ok = await save(
        permissions(item),
        (config) => {
          const version = item.row
            ? { id: item.row.id, version: item.row.version }
            : null;
          if (item.kind === 'property') {
            const data = { name, values: entries };
            return version
              ? updateProperty({ ...data, ...version }, config)
              : createProperty(data, config);
          }
          const base = { name, sort: fields.sort, status: fields.status };
          const image = picture.value === undefined ? null : picture.value;
          if (item.kind === 'category') {
            const data = { ...base, imageUrl: image };
            return version
              ? updateCategory({ ...data, ...version }, config)
              : createCategory({ ...data, parentId: item.parentId }, config);
          }
          const data = { ...base, logoUrl: image };
          return version
            ? updateBrand({ ...data, ...version }, config)
            : createBrand(data, config);
        },
        () => emit('refresh'),
        (field, message) => {
          if (form.getFieldComponentRef(field))
            void form.setFieldError(field, message);
        },
      );
      if (ok && active()) await modal.close();
      else if (blocked.value) modal.setState({ confirmDisabled: true });
    } finally {
      modal.unlock();
    }
  },
});
</script>
<template>
  <Modal
    :title="
      target
        ? $t(target.row ? 'ui.actionTitle.edit' : 'ui.actionTitle.create', [
            $t(`product.entity.${target.kind}`),
          ])
        : ''
    "
    class="w-[min(620px,calc(100vw-2rem))]"
  >
    <div class="mx-4 space-y-3 pb-4">
      <div v-if="problem" class="sticky top-0 z-10">
        <ElAlert type="warning" :title="problem" :closable="false" />
      </div>
      <div
        v-if="target"
        :inert="blocked || !can(...permissions(target))"
        class="space-y-3"
      >
        <p v-if="target.kind === 'category'">
          {{ $t('product.parent') }} ·
          {{ target.parentId === '0' ? $t('product.root') : target.parentName }}
        </p>
        <p
          v-if="target.row && target.kind !== 'property'"
          class="text-muted-foreground"
        >
          {{ $t('product.rename') }}
        </p>
        <Form />
        <template v-if="target.kind === 'property'">
          <div class="flex items-center justify-between">
            <h3 class="text-base font-medium">
              {{ $t('product.values') }} ({{ values.length }}/100)
            </h3>
            <ElButton
              :disabled="values.length >= 100"
              @click="values.push({ id: null, name: '' })"
            >
              {{ $t('product.addValue') }}
            </ElButton>
          </div>
          <div
            v-for="(entry, index) in values"
            :key="index"
            class="flex items-center gap-2"
          >
            <span>{{ index + 1 }}</span>
            <ElInput
              v-model="entry.name"
              :aria-label="`${$t('product.values')} ${index + 1}`"
            />
            <TableAction
              :actions="[
                {
                  type: 'text',
                  danger: true,
                  disabled: values.length === 1,
                  label: $t('product.remove'),
                  onClick: () => remove(index),
                },
              ]"
            />
          </div>
        </template>
        <template v-else>
          <p>
            {{
              $t(target.kind === 'category' ? 'product.image' : 'product.logo')
            }}
            · {{ $t('product.imagesLimit') }}
          </p>
          <Images v-model="picture" v-model:blocked="uploading" />
        </template>
      </div>
    </div>
  </Modal>
</template>
