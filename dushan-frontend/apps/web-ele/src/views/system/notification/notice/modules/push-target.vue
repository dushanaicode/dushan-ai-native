<script lang="ts" setup>
import type { SystemNoticeApi } from '#/api/system/notification/notice';

import { computed, ref } from 'vue';

import { useVbenModal } from '@vben/common-ui';

import {
  ElAlert,
  ElDescriptions,
  ElDescriptionsItem,
  ElMessage,
  ElTag,
} from 'element-plus';

import { useVbenForm } from '#/adapter/form';
import {
  notifySystemError,
  pushNoticeToTargets,
} from '#/api/system/notification/notice';
import { UserTypeEnum } from '#/constants/enums';
import { $t } from '#/locales';
import { useSessionOperation } from '#/services/session/operation';

import {
  isNoticePushSupportedUserType,
  NOTICE_PUSH_MAX_DEPT_COUNT,
  NOTICE_PUSH_MAX_USER_COUNT,
  usePushTargetFormSchema,
} from '../data';

defineOptions({ name: 'SystemNoticePushTarget' });

const emit = defineEmits(['success']);

const operation = useSessionOperation();

const notice = ref<SystemNoticeApi.NoticeRespVO>();
const loadError = ref('');
const submitError = ref('');
const pushResult = ref<null | SystemNoticeApi.NoticeSendRespVO>(null);

const isMemberNotice = computed(
  () =>
    notice.value !== undefined && notice.value.userType === UserTypeEnum.MEMBER,
);
const title = computed(() =>
  notice.value
    ? $t('page.system.notice.sendNamed', [notice.value.title])
    : $t('page.system.notice.sendTitle'),
);
const limitHint = computed(() =>
  isMemberNotice.value
    ? $t('page.system.notice.memberLimit', [NOTICE_PUSH_MAX_USER_COUNT])
    : $t('page.system.notice.staffLimit', [
        NOTICE_PUSH_MAX_DEPT_COUNT,
        NOTICE_PUSH_MAX_USER_COUNT,
      ]),
);

const [Form, formApi] = useVbenForm({
  commonConfig: {
    componentProps: {
      class: 'w-full',
    },
    formItemClass: 'col-span-1',
    labelWidth: 90,
  },
  layout: 'horizontal',
  schema: [],
  showDefaultActions: false,
});

function toStringIds(value: unknown, fieldLabel: string): string[] {
  if (value === undefined || value === null) {
    return [];
  }
  if (!Array.isArray(value)) {
    throw new TypeError($t('page.system.notice.invalidList', [fieldLabel]));
  }

  return value.map((item) => {
    if (typeof item === 'string' && item.trim().length > 0) {
      return item.trim();
    }
    if (typeof item === 'number' && Number.isInteger(item)) {
      return String(item);
    }
    throw new TypeError($t('page.system.notice.invalidId', [fieldLabel]));
  });
}

function hasDeliveryException(summary: SystemNoticeApi.NoticeSendRespVO) {
  return (
    summary.failCount > 0 ||
    summary.skippedCount > 0 ||
    summary.partialFailCount > 0 ||
    summary.partialSkippedCount > 0 ||
    summary.unknownCount > 0 ||
    summary.channelResults.some(
      (item) =>
        item.failCount > 0 ||
        item.skippedCount > 0 ||
        item.unknownCount > 0 ||
        item.failureReasons.length > 0 ||
        item.skipReasons.length > 0,
    )
  );
}

const [Modal, modalApi] = useVbenModal({
  async onConfirm() {
    const isCurrent = operation.bindTarget();
    if (!isCurrent()) return;
    if (pushResult.value !== null) {
      await modalApi.close();
      if (!operation.isCurrent()) return;
      return;
    }

    if (!notice.value || loadError.value !== '') {
      ElMessage.error(
        loadError.value === ''
          ? $t('page.system.notice.noRecipients')
          : loadError.value,
      );
      return;
    }

    const { valid } = await formApi.validate();
    if (!valid || !isCurrent()) {
      return;
    }

    const values = await formApi.getValues();
    if (!isCurrent()) return;
    let userIds: string[];
    let deptIds: string[];
    try {
      userIds = toStringIds(
        values.userIds,
        isMemberNotice.value
          ? $t('page.system.notice.members')
          : $t('page.system.notice.users'),
      );
      deptIds = isMemberNotice.value
        ? []
        : toStringIds(values.deptIds, $t('page.system.notice.departments'));
    } catch (error) {
      ElMessage.error(
        error instanceof Error
          ? error.message
          : $t('page.system.notice.invalidTargets'),
      );
      return;
    }

    if (isMemberNotice.value) {
      if (userIds.length === 0) {
        ElMessage.warning(
          $t('ui.formRules.selectRequired', [$t('page.system.notice.members')]),
        );
        return;
      }
      if (userIds.length > NOTICE_PUSH_MAX_USER_COUNT) {
        ElMessage.warning(
          $t('page.system.notice.tooManyMembers', [
            userIds.length,
            NOTICE_PUSH_MAX_USER_COUNT,
          ]),
        );
        return;
      }
    } else {
      if (deptIds.length === 0 && userIds.length === 0) {
        ElMessage.warning($t('page.system.notice.selectTargets'));
        return;
      }
      if (deptIds.length > NOTICE_PUSH_MAX_DEPT_COUNT) {
        ElMessage.warning(
          $t('page.system.notice.tooManyDepartments', [
            deptIds.length,
            NOTICE_PUSH_MAX_DEPT_COUNT,
          ]),
        );
        return;
      }
      if (userIds.length > NOTICE_PUSH_MAX_USER_COUNT) {
        ElMessage.warning(
          $t('page.system.notice.tooManyUsers', [
            userIds.length,
            NOTICE_PUSH_MAX_USER_COUNT,
          ]),
        );
        return;
      }
    }

    submitError.value = '';
    modalApi.lock();
    try {
      const summary = await pushNoticeToTargets(
        {
          deptIds,
          id: notice.value.id,
          userIds,
        },
        operation.config,
      );
      if (!isCurrent()) return;
      emit('success');
      if (hasDeliveryException(summary)) {
        pushResult.value = summary;
        modalApi.setState({ showConfirmButton: false });
        ElMessage.warning($t('utils.notification.pushPartialDelivery'));
      } else {
        await modalApi.close();
        if (!operation.isCurrent()) return;
        ElMessage.success($t('utils.notification.pushSuccess'));
      }
    } catch (error) {
      if (!isCurrent()) return;
      submitError.value = notifySystemError(
        error,
        $t('page.system.notice.sendFailed'),
      );
    } finally {
      modalApi.unlock();
    }
  },
  async onOpenChange(isOpen: boolean) {
    operation.changeTarget();
    if (!isOpen) {
      notice.value = undefined;
      loadError.value = '';
      submitError.value = '';
      pushResult.value = null;
      modalApi.setState({ confirmDisabled: false, showConfirmButton: true });
      return;
    }

    loadError.value = '';
    submitError.value = '';
    pushResult.value = null;
    modalApi.setState({ showConfirmButton: true });
    const data = modalApi.getData() as
      | null
      | Partial<SystemNoticeApi.NoticeRespVO>
      | undefined;

    if (!data || typeof data.id !== 'string' || data.id.trim().length === 0) {
      notice.value = undefined;
      loadError.value = $t('page.system.notice.missingSelection');
      formApi.setState({ schema: [] });
      modalApi.setState({ confirmDisabled: true });
      ElMessage.error(loadError.value);
      return;
    }

    if (!isNoticePushSupportedUserType(data.userType)) {
      notice.value = undefined;
      loadError.value = $t('page.system.notice.invalidRecipientType');
      formApi.setState({ schema: [] });
      modalApi.setState({ confirmDisabled: true });
      ElMessage.error(loadError.value);
      return;
    }

    notice.value = data as SystemNoticeApi.NoticeRespVO;
    modalApi.setState({ confirmDisabled: false });
    formApi.setState({
      schema: usePushTargetFormSchema(notice.value.userType),
    });
    await formApi.resetForm();
  },
});
</script>

<template>
  <Modal class="w-[640px]" :title="title">
    <ElAlert
      v-if="loadError"
      :closable="false"
      :title="loadError"
      class="mx-4 mb-3"
      show-icon
      type="error"
    />
    <ElAlert
      v-if="submitError"
      :closable="false"
      :title="submitError"
      class="mx-4 mb-3"
      show-icon
      type="error"
    />
    <div v-if="pushResult" class="mx-4 flex flex-col gap-3">
      <ElAlert
        :closable="false"
        :title="$t('utils.notification.pushPartialDelivery')"
        show-icon
        type="warning"
      />
      <ElDescriptions
        :column="4"
        border
        size="small"
        :title="$t('utils.notification.pushSummary.title')"
      >
        <ElDescriptionsItem
          :label="$t('utils.notification.pushSummary.totalCount')"
        >
          {{ pushResult.totalCount }}
        </ElDescriptionsItem>
        <ElDescriptionsItem
          :label="$t('utils.notification.pushSummary.successCount')"
        >
          {{ pushResult.successCount }}
        </ElDescriptionsItem>
        <ElDescriptionsItem
          :label="$t('utils.notification.pushSummary.finalDeliveredCount')"
        >
          {{ pushResult.finalDeliveredCount }}
        </ElDescriptionsItem>
        <ElDescriptionsItem
          :label="$t('utils.notification.pushSummary.unknownCount')"
        >
          {{ pushResult.unknownCount }}
        </ElDescriptionsItem>
        <ElDescriptionsItem
          :label="$t('utils.notification.pushSummary.failCount')"
        >
          {{ pushResult.failCount }}
        </ElDescriptionsItem>
        <ElDescriptionsItem
          :label="$t('utils.notification.pushSummary.partialFailCount')"
        >
          {{ pushResult.partialFailCount }}
        </ElDescriptionsItem>
        <ElDescriptionsItem
          :label="$t('utils.notification.pushSummary.skippedCount')"
        >
          {{ pushResult.skippedCount }}
        </ElDescriptionsItem>
        <ElDescriptionsItem
          :label="$t('utils.notification.pushSummary.partialSkippedCount')"
        >
          {{ pushResult.partialSkippedCount }}
        </ElDescriptionsItem>
      </ElDescriptions>

      <div
        v-for="channel in pushResult.channelResults"
        :key="channel.channelCode"
        class="rounded border border-border p-3"
      >
        <div class="mb-2 flex items-center justify-between">
          <span class="text-sm font-medium">
            {{
              $t('utils.notification.pushSummary.channel', {
                code: channel.channelCode,
              })
            }}
          </span>
          <div class="flex flex-wrap gap-1">
            <ElTag size="small" type="success">
              {{
                $t('utils.notification.pushSummary.channelAccepted', {
                  count: channel.successCount,
                })
              }}
            </ElTag>
            <ElTag size="small" type="primary">
              {{
                $t('utils.notification.pushSummary.channelDelivered', {
                  count: channel.finalDeliveredCount,
                })
              }}
            </ElTag>
            <ElTag size="small" type="danger">
              {{
                $t('utils.notification.pushSummary.channelFailed', {
                  count: channel.failCount,
                })
              }}
            </ElTag>
            <ElTag size="small" type="warning">
              {{
                $t('utils.notification.pushSummary.channelSkipped', {
                  count: channel.skippedCount,
                })
              }}
            </ElTag>
            <ElTag size="small" type="info">
              {{
                $t('utils.notification.pushSummary.channelUnknown', {
                  count: channel.unknownCount,
                })
              }}
            </ElTag>
          </div>
        </div>
        <div class="space-y-1 text-xs text-muted-foreground">
          <div>
            <span>{{ $t('utils.notification.pushSummary.skipReasons') }}</span>
            <span>
              {{
                channel.skipReasons.length > 0
                  ? channel.skipReasons.join(
                      $t('page.system.notice.reasonSeparator'),
                    )
                  : $t('utils.notification.pushSummary.none')
              }}
            </span>
          </div>
          <div>
            <span>{{
              $t('utils.notification.pushSummary.failureReasons')
            }}</span>
            <span>
              {{
                channel.failureReasons.length > 0
                  ? channel.failureReasons.join(
                      $t('page.system.notice.reasonSeparator'),
                    )
                  : $t('utils.notification.pushSummary.none')
              }}
            </span>
          </div>
          <div v-if="channel.retryUserIds.length > 0">
            <span>{{
              $t('utils.notification.pushSummary.retryableUsers')
            }}</span>
            <span>{{ channel.retryUserIds.length }}</span>
          </div>
        </div>
      </div>
    </div>
    <template v-else-if="!loadError">
      <ElAlert
        v-if="notice"
        :closable="false"
        :title="limitHint"
        class="mx-4 mb-3"
        show-icon
        type="info"
      />
      <Form class="mx-4" />
    </template>
  </Modal>
</template>
