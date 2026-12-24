<script setup lang="ts">
import type { SpuDetail, SpuEdit } from '#/api/product/spu';

import { nextTick, ref, shallowRef, useTemplateRef } from 'vue';

import { useVbenModal } from '@vben/common-ui';

import { ElAlert, ElImage, ElSkeleton, ElTag } from 'element-plus';

import { useVbenForm } from '#/adapter/form';
import { createSpu, getSpu, SaleStatus, updateSpu } from '#/api/product/spu';
import { useDescription } from '#/components';
import { $t } from '#/locales';

import Images from '../../modules/images.vue';
import { editorQueries, useProductOperation } from '../../operation';
import { statusLabel, useDetailSchema, useFormSchema } from '../data';
import SkuTable from './sku-table.vue';

type Target = { id: string; kind: 'detail' | 'edit' } | { kind: 'create' };
const emit = defineEmits<{ refresh: [] }>();
const { can, save, read, config, changeTarget, bindTarget, blocked, problem } =
  useProductOperation();
const target = shallowRef<Target>();
const row = shallowRef<SpuDetail>();
const images = ref<string[]>([]);
const uploading = ref(false);
const ready = ref(false);
const table = useTemplateRef<InstanceType<typeof SkuTable>>('table');
const [Descriptions] = useDescription({
  componentProps: {
    bordered: true,
    column: window.matchMedia('(min-width: 640px)').matches ? 2 : 1,
    labelStyle: { width: '124px' },
  },
  schema: useDetailSchema(),
});
const [Form, form] = useVbenForm({
  commonConfig: { componentProps: { class: 'w-full' }, labelWidth: 118 },
  schema: [],
  showDefaultActions: false,
  wrapperClass: 'grid-cols-1 md:grid-cols-2',
});
function permissions(item: Target) {
  const codes = ['product:spu:query'];
  if (item.kind !== 'detail')
    codes.push(
      item.kind === 'create' ? 'product:spu:create' : 'product:spu:update',
      ...editorQueries,
    );
  return codes;
}
const [Modal, modal] = useVbenModal({
  confirmDisabled: true,
  async onOpenChange(open) {
    changeTarget();
    ready.value = false;
    row.value = undefined;
    modal.setState({ confirmDisabled: true });
    const active = bindTarget();
    if (!open || !active()) return;
    const item = modal.getData<Target>();
    target.value = item;
    const codes = permissions(item);
    if (!can(...codes)) {
      problem.value = $t('product.denied');
      return;
    }
    if (item.kind !== 'create') {
      try {
        const result = await read(() => getSpu(item.id, config()));
        if (!active() || !can(...codes)) return;
        row.value = result;
      } catch (error) {
        if (!active()) return;
        if (!can(...codes)) problem.value = $t('product.denied');
        else if (!problem.value) throw error;
        return;
      }
    }
    images.value = row.value ? [...row.value.imageUrls] : [];
    if (item.kind === 'detail') {
      ready.value = true;
      return;
    }
    form.setState({ schema: useFormSchema(row.value) });
    ready.value = true;
    await nextTick();
    if (!active()) return;
    await form.resetForm();
    if (!active()) return;
    if (row.value) {
      const { name, categoryId, brandId, sort, description, fulfillmentType } =
        row.value;
      await form.setValues({
        name,
        categoryId,
        fulfillmentType,
        sort,
        brandId: brandId === null ? undefined : brandId,
        description: description === null ? '' : description,
      });
    }
    if (active() && can(...codes)) modal.setState({ confirmDisabled: false });
  },
  async onConfirm() {
    const item = target.value;
    const skuTable = table.value;
    const active = bindTarget();
    if (
      !item ||
      !skuTable ||
      item.kind === 'detail' ||
      !active() ||
      modal.store.state.confirmDisabled ||
      modal.store.state.submitting ||
      !can(...permissions(item))
    )
      return;
    modal.lock();
    try {
      const { valid } = await form.validate();
      if (!valid || !active()) return;
      const values = await form.getValues<{
        brandId?: string;
        categoryId: string;
        description?: string;
        fulfillmentType: SpuEdit['fulfillmentType'];
        name: string;
        sort: number;
      }>();
      if (!active() || !can(...permissions(item))) return;
      if (uploading.value) {
        problem.value = $t('product.uploadBlocked');
        return;
      }
      const current = row.value;
      if (
        current &&
        current.status === SaleStatus.ON &&
        images.value.length === 0
      ) {
        problem.value = $t('product.needCover');
        return;
      }
      const description = values.description?.trim();
      let skus: SpuEdit['skus'];
      try {
        skus = skuTable.collect();
      } catch (error) {
        if (!(error instanceof RangeError)) throw error;
        problem.value = error.message;
        return;
      }
      const data: SpuEdit = {
        name: values.name.trim(),
        categoryId: values.categoryId,
        fulfillmentType: values.fulfillmentType,
        brandId: values.brandId === undefined ? null : values.brandId,
        sort: values.sort,
        description:
          description === undefined || description === '' ? null : description,
        imageUrls: [...images.value],
        skus,
      };
      const ok = await save(
        permissions(item),
        (options) =>
          current
            ? updateSpu(
                { ...data, id: current.id, version: current.version },
                options,
              )
            : createSpu(data, options),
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
    class="w-[min(1320px,calc(100vw-2rem))]"
    :title="
      target
        ? target.kind === 'detail'
          ? $t('product.spuDetail')
          : $t(`ui.actionTitle.${target.kind}`, [$t('product.entity.spu')])
        : ''
    "
    :show-confirm-button="target?.kind !== 'detail'"
    :show-cancel-button="target?.kind !== 'detail'"
  >
    <div class="min-w-0 space-y-4">
      <div v-if="problem" class="sticky top-0 z-10">
        <ElAlert type="warning" :title="problem" :closable="false" show-icon />
      </div>
      <ElSkeleton v-if="!ready && !problem" animated :rows="5" />
      <div
        v-if="target && ready"
        :inert="blocked || !can(...permissions(target))"
        class="space-y-4"
      >
        <div class="flex flex-wrap items-center gap-3">
          <span class="text-base font-medium">{{ $t('product.basic') }}</span>
          <ElTag
            v-if="row"
            :type="row.status === SaleStatus.ON ? 'success' : 'info'"
          >
            {{ statusLabel(row.status) }}
          </ElTag>
          <span v-else class="text-muted-foreground">{{
            $t('product.newOffline')
          }}</span>
          <span v-if="target.kind === 'detail' && row">
            {{ $t('product.fulfillmentType') }} ·
            {{ $t(`product.${row.fulfillmentType}`) }}
          </span>
        </div>
        <template v-if="target.kind === 'detail' && row">
          <Descriptions :data="row" />
          <p class="whitespace-pre-wrap break-all">{{ row.description }}</p>
          <div class="flex flex-wrap items-center gap-2">
            <ElTag v-if="images.length > 0">{{ $t('product.cover') }}</ElTag>
            <ElImage
              v-for="url in images"
              :key="url"
              :src="url"
              fit="cover"
              class="size-20 rounded"
              :preview-src-list="[url]"
              preview-teleported
            />
          </div>
        </template>
        <template v-else>
          <Form />
          <div class="flex flex-wrap items-center gap-3">
            <span class="text-base font-medium">{{
              $t('product.images')
            }}</span>
            <span class="text-muted-foreground">
              {{ $t('product.galleryLimit') }} ·
              {{ $t('product.imagesLimit') }}
            </span>
          </div>
          <Images v-model="images" v-model:blocked="uploading" multiple />
        </template>
        <h3 class="text-base font-medium">{{ $t('product.variants') }}</h3>
        <SkuTable
          ref="table"
          :skus="row ? row.skus : []"
          :readonly="target.kind === 'detail'"
        />
      </div>
    </div>
  </Modal>
</template>
