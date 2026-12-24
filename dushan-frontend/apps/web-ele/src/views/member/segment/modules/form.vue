<script lang="ts" setup>
import type { SegmentRuleGroupDraft } from '../rule-schema';
import type { SegmentReferenceOptions } from './rule-group-editor.vue';

import type { MemberSegmentApi } from '#/api/member/segment';

import { computed, onUnmounted, ref } from 'vue';

import { useAccess } from '@vben/access';
import { useVbenModal } from '@vben/common-ui';

import { ElAlert, ElMessage } from 'element-plus';

import { useVbenForm } from '#/adapter/form';
import { getSimpleMemberGroupList } from '#/api/member/group';
import { getSimpleMemberLevelList } from '#/api/member/level';
import {
  createMemberSegment,
  getMemberSegment,
  updateMemberSegment,
} from '#/api/member/segment';
import { getSimpleMemberTagList } from '#/api/member/tag';
import { $t } from '#/locales';
import { useSessionOperation } from '#/services/session/operation';

import { useFormSchema } from '../data';
import {
  createEmptyRuleGroup,
  parseRuleExpressionToDraft,
  SegmentRuleParseError,
  validateAndBuildRuleExpression,
} from '../rule-schema';
import MemberSegmentRuleGroupEditor from './rule-group-editor.vue';

defineOptions({ name: 'MemberSegmentForm' });

const emit = defineEmits<{ success: [] }>();

const operation = useSessionOperation();

interface SegmentBasicValues {
  description?: null | string;
  id?: string;
  name: string;
  status: number;
}

const { hasAccessByCodes } = useAccess();

const mode = ref<'create' | 'edit'>('create');
const editingId = ref('');
const loadError = ref('');
const ready = ref(false);
const formData = ref<MemberSegmentApi.SegmentRespVO>();
const ruleDraft = ref<SegmentRuleGroupDraft>(createEmptyRuleGroup('and'));
const references = ref<SegmentReferenceOptions>({
  groups: [],
  levels: [],
  tags: [],
});
let loadController: AbortController | null = null;

const title = computed(() =>
  $t(mode.value === 'edit' ? 'ui.actionTitle.edit' : 'ui.actionTitle.create', [
    $t('page.member.segment.formLabel'),
  ]),
);

const [Form, formApi] = useVbenForm({
  commonConfig: {
    componentProps: { class: 'w-full' },
    labelWidth: 90,
  },
  layout: 'horizontal',
  schema: useFormSchema(),
  showDefaultActions: false,
  wrapperClass: 'grid-cols-1 md:grid-cols-2',
});

function abortLoad() {
  loadController?.abort();
  loadController = null;
}

onUnmounted(abortLoad);

async function loadReferences() {
  const canQueryLevels = hasAccessByCodes([
    'member:level:query',
    'member:user:query',
  ]);
  const canQueryGroups = hasAccessByCodes([
    'member:group:query',
    'member:user:query',
  ]);
  const canQueryTags = hasAccessByCodes([
    'member:tag:query',
    'member:user:query',
  ]);

  const [levels, groups, tags] = await Promise.all([
    canQueryLevels ? getSimpleMemberLevelList() : Promise.resolve([]),
    canQueryGroups ? getSimpleMemberGroupList() : Promise.resolve([]),
    canQueryTags ? getSimpleMemberTagList() : Promise.resolve([]),
  ]);

  references.value = {
    groups: groups.map((item) => ({ label: item.name, value: item.id })),
    levels: levels.map((item) => ({ label: item.name, value: item.id })),
    tags: tags.map((item) => ({ label: item.name, value: item.id })),
  };
}

const [Modal, modalApi] = useVbenModal({
  confirmDisabled: true,
  async onConfirm() {
    const isCurrent = operation.bindTarget();
    if (!isCurrent()) return;
    if (loadError.value.length > 0 || !ready.value) {
      ElMessage.error(
        loadError.value.length > 0
          ? loadError.value
          : $t('page.member.segment.notReady'),
      );
      return;
    }

    const { valid } = await formApi.validate();
    if (!valid || !isCurrent()) return;

    const ruleResult = validateAndBuildRuleExpression(ruleDraft.value);
    if (!ruleResult.ok) {
      if (!ruleResult.error) {
        throw new Error($t('page.member.rule.validation'));
      }
      ElMessage.warning(ruleResult.error);
      return;
    }

    modalApi.lock();
    try {
      const values = (await formApi.getValues()) as SegmentBasicValues;
      if (!isCurrent()) return;
      const description = values.description?.trim() || undefined;
      const payload: MemberSegmentApi.SegmentSaveReqVO = {
        description,
        name: values.name.trim(),
        ruleExpression: ruleResult.value,
        status: values.status,
      };
      if (mode.value === 'edit') {
        const original = formData.value;
        if (!original || original.id !== editingId.value) {
          ElMessage.error($t('page.member.segment.invalidTarget'));
          return;
        }
        payload.id = original.id;
        if (original.description && payload.description === undefined) {
          payload.description = null;
        }
        await updateMemberSegment(payload, operation.config);
        if (!isCurrent()) return;
      } else {
        await createMemberSegment(payload, operation.config);
        if (!isCurrent()) return;
      }
      await modalApi.close();
      if (!operation.isCurrent()) return;
      emit('success');
      ElMessage.success($t('ui.actionMessage.operationSuccess'));
    } finally {
      modalApi.unlock();
    }
  },
  async onOpenChange(isOpen) {
    operation.changeTarget();
    const isCurrent = operation.bindTarget();
    if (isOpen && !isCurrent()) return;
    abortLoad();
    formData.value = undefined;
    editingId.value = '';
    loadError.value = '';
    ready.value = false;
    ruleDraft.value = createEmptyRuleGroup('and');
    if (!isOpen) {
      mode.value = 'create';
      modalApi.setState({ confirmDisabled: true });
      return;
    }

    const data = modalApi.sharedData.payload as
      | MemberSegmentApi.SegmentRespVO
      | null
      | undefined;
    const isCreate = data === null || data === undefined;
    mode.value = isCreate ? 'create' : 'edit';

    let targetId = '';
    if (!isCreate) {
      if (
        typeof data !== 'object' ||
        typeof data.id !== 'string' ||
        data.id.trim().length === 0
      ) {
        loadError.value = $t('page.member.segment.missingId');
        modalApi.setState({ confirmDisabled: true });
        ElMessage.error(loadError.value);
        return;
      }
      targetId = data.id.trim();
      editingId.value = targetId;
    }

    const currentController = new AbortController();
    loadController = currentController;
    modalApi.setState({ confirmDisabled: true });
    modalApi.lock();
    try {
      await loadReferences();
      if (currentController.signal.aborted || !isCurrent()) return;
      if (isCreate) {
        ruleDraft.value = createEmptyRuleGroup('and');
        ready.value = true;
        modalApi.setState({ confirmDisabled: false });
        return;
      }
      const detail = await getMemberSegment(targetId, {
        signal: currentController.signal,
      });
      if (currentController.signal.aborted || !isCurrent()) return;
      const parsedDraft = parseRuleExpressionToDraft(detail.ruleExpression);
      formData.value = detail;
      await formApi.setValues({
        description: detail.description ?? '',
        id: detail.id,
        name: detail.name,
        status: detail.status,
      });
      if (currentController.signal.aborted || !isCurrent()) return;
      ruleDraft.value = parsedDraft;
      ready.value = true;
      modalApi.setState({ confirmDisabled: false });
    } catch (error) {
      if (currentController.signal.aborted || !isCurrent()) return;
      loadError.value =
        error instanceof SegmentRuleParseError
          ? error.message
          : $t('page.member.segment.loadError');
      modalApi.setState({ confirmDisabled: true });
      ElMessage.error(loadError.value);
    } finally {
      if (loadController === currentController) {
        loadController = null;
      }
      modalApi.unlock();
    }
  },
});
</script>

<template>
  <Modal :title="title" class="w-[min(920px,calc(100vw-2rem))]">
    <div class="mx-4 flex flex-col gap-4">
      <ElAlert
        v-if="loadError"
        :closable="false"
        :title="loadError"
        show-icon
        type="error"
      />
      <Form />

      <div class="flex flex-col gap-2">
        <div class="text-sm font-medium">
          {{ $t('page.member.segment.rulesTitle') }}
        </div>
        <MemberSegmentRuleGroupEditor
          v-model:group="ruleDraft"
          :depth="0"
          :references="references"
        />
      </div>
    </div>
  </Modal>
</template>
