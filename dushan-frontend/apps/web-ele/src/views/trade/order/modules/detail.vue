<script lang="ts" setup>
import type { OrderAction, useTradeDetail } from '../../operation';

import type { OrderDetail } from '#/api/trade';

import { watch } from 'vue';

import { useVbenModal } from '@vben/common-ui';

import { ElAlert, ElButton, ElTimeline, ElTimelineItem } from 'element-plus';

import { useDescription } from '#/components';
import { $t } from '#/locales';

import { descriptionProps, time } from '../../../pay/order/fields';
import { actorName, tradeLabel } from '../../data';
import { useDetailSchema } from '../data';
import ActionForm from './action-form.vue';

const props = defineProps<{
  trade: ReturnType<typeof useTradeDetail<OrderDetail, OrderAction>>;
}>();
const emit = defineEmits<{ refresh: [id: string] }>();
const { action, actions, busy, close, detail, warning } = props.trade;
const [Modal, modal] = useVbenModal({
  openAutoFocus: true,
  onBeforeClose: () => !action.value && !(busy.value && detail.value),
  onOpenChange(open) {
    if (!open) close();
  },
});
watch([detail, busy], ([row, loading]) => {
  if (!row && !loading) void modal.close();
});
const [Descriptions] = useDescription({
  componentProps: descriptionProps(),
  data: detail,
  schema: useDetailSchema(
    props.trade.config.__session.userId,
    props.trade.can,
    warning,
  ),
});
</script>
<template>
  <Modal
    class="w-[min(760px,calc(100vw-2rem))]"
    :title="$t('trade.orderDetail')"
    :loading="busy && !detail"
    :show-confirm-button="false"
    :show-cancel-button="false"
  >
    <div v-if="detail" :inert="!!action" class="flex flex-col gap-4">
      <ActionForm
        v-if="action"
        :key="action"
        :item="action"
        :row="detail"
        :trade="trade"
      />
      <ElAlert
        v-if="warning"
        :title="warning"
        type="warning"
        show-icon
        :closable="false"
      />
      <ElAlert
        v-if="detail.reviewRequired"
        :title="$t('trade.review')"
        type="warning"
        show-icon
        :closable="false"
      />

      <Descriptions />

      <ElAlert
        v-if="detail.payState === 'PAID' && !detail.refundState"
        :title="$t('trade.paidHelp')"
        :closable="false"
        type="info"
      />

      <section>
        <h3 class="mb-4 text-base font-medium">{{ $t('trade.timeline') }}</h3>
        <ElTimeline>
          <ElTimelineItem
            v-for="event in detail.timeline"
            :key="event.orderVersion"
            :timestamp="time(event.occurredAt)"
            placement="top"
          >
            <span class="font-medium">{{
              $t(`trade.log.${event.action}`)
            }}</span>
            · {{ actorName(event) }}
            <p v-if="event.reason">{{ event.reason }}</p>
          </ElTimelineItem>
        </ElTimeline>
      </section>
    </div>
    <template #footer>
      <template v-if="detail">
        <div class="flex flex-wrap justify-end gap-2 [&_.el-button]:ml-0">
          <ElButton
            :disabled="busy || !!action"
            @click="emit('refresh', detail.id)"
          >
            {{ $t('trade.refresh') }}
          </ElButton>
          <ElButton
            v-for="item in actions"
            :key="item"
            :type="
              item === 'cancel'
                ? 'danger'
                : item === 'release'
                  ? 'default'
                  : 'primary'
            "
            :disabled="busy || !!action"
            @click="action = item"
          >
            {{ tradeLabel(item) }}
          </ElButton>
        </div>
      </template>
    </template>
  </Modal>
</template>
