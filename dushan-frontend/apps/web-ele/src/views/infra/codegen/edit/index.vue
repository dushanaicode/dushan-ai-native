<script lang="ts" setup>
import type { InfraCodegenApi } from '#/api/infra/codegen';
import type { StepWizardExposes } from '#/components';

import { computed, onMounted, ref } from 'vue';
import { useRoute, useRouter } from 'vue-router';

import { Page } from '@vben/common-ui';

import { ElAlert, ElButton, ElLoading, ElMessage } from 'element-plus';

import { getErrorMessage, notifyError } from '#/api/error-feedback';
import { getCodegenDetail, updateCodegen } from '#/api/infra/codegen';
import { StepWizard } from '#/components';
import { InfraCodegenTemplateTypeEnum } from '#/constants/enums';
import { $t } from '#/locales';
import { useSessionOperation } from '#/services/session/operation';

import BasicInfo from '../modules/basic-info.vue';
import ColumnInfo from '../modules/column-info.vue';
import GenerationInfo from '../modules/generation-info.vue';

defineOptions({ name: 'InfraCodegenEdit' });

const operation = useSessionOperation();

const route = useRoute();
const router = useRouter();

const loading = ref(false);
const loadError = ref('');
const currentStep = ref(0);
const detail = ref<InfraCodegenApi.CodegenDetailRespVO>();
const wizardRef = ref<StepWizardExposes>();
const basicInfoRef = ref<InstanceType<typeof BasicInfo>>();
const columnInfoRef = ref<InstanceType<typeof ColumnInfo>>();
const generationInfoRef = ref<InstanceType<typeof GenerationInfo>>();

const steps = [
  { title: $t('infraTools.codegen.basicInfo') },
  { title: $t('infraTools.codegen.columnSettings') },
  { title: $t('infraTools.codegen.generationSettings') },
];

const table = computed(() =>
  detail.value === undefined ? undefined : detail.value.table,
);
const columns = computed(() =>
  detail.value === undefined ? [] : detail.value.columns,
);
const isFirstStep = computed(() => currentStep.value === 0);
const isLastStep = computed(() => currentStep.value === steps.length - 1);
const canSave = computed(
  () =>
    !loading.value &&
    loadError.value === '' &&
    detail.value !== undefined &&
    detail.value.columns.length > 0,
);
const pageTitle = computed(() =>
  table.value
    ? $t('infraTools.codegen.editTable', [table.value.tableName])
    : $t('infraTools.codegenEdit'),
);

function requireNonEmptyString(value: unknown, fieldLabel: string): string {
  if (typeof value !== 'string' || value.trim().length === 0) {
    throw new Error($t('infraTools.codegen.fieldRequired', [fieldLabel]));
  }
  return value.trim();
}

function toNullableString(value: unknown): null | string {
  if (value === undefined || value === null) {
    return null;
  }
  if (typeof value !== 'string') {
    throw new TypeError($t('infraTools.codegen.invalidText'));
  }
  const trimmed = value.trim();
  return trimmed.length > 0 ? trimmed : null;
}

function requireFiniteNumber(value: unknown, fieldLabel: string): number {
  if (typeof value === 'number' && Number.isFinite(value)) {
    return value;
  }
  throw new Error($t('infraTools.codegen.numberRequired', [fieldLabel]));
}

function requireBoolean(value: unknown, fieldLabel: string): boolean {
  if (typeof value === 'boolean') {
    return value;
  }
  throw new Error($t('infraTools.codegen.booleanRequired', [fieldLabel]));
}

function parseSubJoinMany(value: unknown): boolean {
  if (value === undefined || value === null) {
    return true;
  }
  if (typeof value === 'boolean') {
    return value;
  }
  throw new Error($t('infraTools.codegen.invalidRelationship'));
}

function normalizeTemplateFields(
  values: Partial<InfraCodegenApi.CodegenTableRespVO>,
  templateType: number,
) {
  if (templateType === InfraCodegenTemplateTypeEnum.TREE) {
    return {
      masterTableId: null,
      subJoinColumnId: null,
      subJoinMany: null,
      treeNameColumnId: requireNonEmptyString(
        values.treeNameColumnId,
        $t('infraTools.labelField'),
      ),
      treeParentColumnId: requireNonEmptyString(
        values.treeParentColumnId,
        $t('infraTools.codegen.parentIdField'),
      ),
    };
  }

  if (templateType === InfraCodegenTemplateTypeEnum.SUB) {
    return {
      masterTableId: requireNonEmptyString(
        values.masterTableId,
        $t('infraTools.codegen.masterTable'),
      ),
      subJoinColumnId: requireNonEmptyString(
        values.subJoinColumnId,
        $t('infraTools.codegen.joinField'),
      ),
      subJoinMany: parseSubJoinMany(values.subJoinMany),
      treeNameColumnId: null,
      treeParentColumnId: null,
    };
  }

  if (templateType === InfraCodegenTemplateTypeEnum.CRUD) {
    return {
      masterTableId: null,
      subJoinColumnId: null,
      subJoinMany: null,
      treeNameColumnId: null,
      treeParentColumnId: null,
    };
  }

  throw new Error(
    $t('infraTools.codegen.unsupportedTemplate', [String(templateType)]),
  );
}

function normalizeCodegenUpdatePayload(
  originalTable: InfraCodegenApi.CodegenTableRespVO,
  basicValues: Partial<InfraCodegenApi.CodegenTableRespVO>,
  generationValues: Partial<InfraCodegenApi.CodegenTableRespVO>,
  columnValues: InfraCodegenApi.CodegenColumnRespVO[],
): InfraCodegenApi.CodegenUpdateReqVO {
  if (columnValues.length === 0) {
    throw new Error($t('infraTools.codegen.emptyColumns'));
  }

  const templateType = requireFiniteNumber(
    generationValues.templateType,
    $t('infraTools.codegen.generationTemplate'),
  );
  const templateFields = normalizeTemplateFields(
    generationValues,
    templateType,
  );

  return {
    columns: columnValues.map((column) => ({
      columnComment: column.columnComment,
      columnName: column.columnName,
      createOperation: column.createOperation,
      dataType: column.dataType,
      dictType: toNullableString(column.dictType),
      example: toNullableString(column.example),
      fieldName: column.fieldName,
      fieldType: column.fieldType,
      htmlType: column.htmlType,
      id: column.id,
      listOperation: column.listOperation,
      listOperationCondition: column.listOperationCondition,
      listOperationResult: column.listOperationResult,
      nullable: column.nullable,
      orderNo: column.orderNo,
      primaryKey: column.primaryKey,
      tableId: column.tableId,
      updateOperation: column.updateOperation,
    })),
    table: {
      author: requireNonEmptyString(
        basicValues.author,
        $t('infraTools.codegen.author'),
      ),
      createTime:
        originalTable.createTime === undefined
          ? null
          : originalTable.createTime,
      dataSourceConfigId: originalTable.dataSourceConfigId,
      businessName: requireNonEmptyString(
        generationValues.businessName,
        $t('infraTools.codegen.businessName'),
      ),
      classComment: requireNonEmptyString(
        generationValues.classComment,
        $t('infraTools.codegen.classDescription'),
      ),
      className: requireNonEmptyString(
        basicValues.className,
        $t('infraTools.codegen.className'),
      ),
      enableExport: requireBoolean(
        generationValues.enableExport,
        $t('infraTools.codegen.enableExport'),
      ),
      frontType: requireFiniteNumber(
        generationValues.frontType,
        $t('infraTools.codegen.frontend'),
      ),
      id: originalTable.id,
      moduleName: requireNonEmptyString(
        generationValues.moduleName,
        $t('infraTools.codegen.moduleName'),
      ),
      parentMenuId: requireNonEmptyString(
        generationValues.parentMenuId,
        $t('infraTools.codegen.parentMenu'),
      ),
      remark: toNullableString(basicValues.remark),
      scene: requireFiniteNumber(
        generationValues.scene,
        $t('infraTools.codegen.scene'),
      ),
      tableComment: requireNonEmptyString(
        basicValues.tableComment,
        $t('infraTools.codegen.tableDescription'),
      ),
      tableName: requireNonEmptyString(
        basicValues.tableName,
        $t('infraTools.codegen.tableName'),
      ),
      templateType,
      updateTime:
        originalTable.updateTime === undefined
          ? null
          : originalTable.updateTime,
      ...templateFields,
    },
  };
}

function parseTableId() {
  const raw = route.query.id;
  const first = Array.isArray(raw) ? raw[0] : raw;
  const tableId = typeof first === 'string' ? first.trim() : '';
  return tableId.length > 0 ? tableId : undefined;
}

function assertCodegenDetail(
  loaded: unknown,
): asserts loaded is InfraCodegenApi.CodegenDetailRespVO {
  if (!loaded || typeof loaded !== 'object') {
    throw new Error($t('infraTools.codegen.invalidResponse'));
  }
  const candidate = loaded as Partial<InfraCodegenApi.CodegenDetailRespVO>;
  if (
    !candidate.table ||
    typeof candidate.table !== 'object' ||
    typeof candidate.table.id !== 'string' ||
    candidate.table.id.trim().length === 0
  ) {
    throw new Error($t('infraTools.codegen.missingTableInfo'));
  }
  if (!Array.isArray(candidate.columns) || candidate.columns.length === 0) {
    throw new Error($t('infraTools.codegen.missingColumns'));
  }
}

async function loadDetail() {
  const tableId = parseTableId();
  if (!tableId) {
    loadError.value = $t('infraTools.codegen.missingTableId');
    ElMessage.error(loadError.value);
    await router.push('/infra/codegen');
    return;
  }

  loading.value = true;
  loadError.value = '';
  try {
    const loaded = await getCodegenDetail(tableId);
    assertCodegenDetail(loaded);
    detail.value = loaded;
  } catch (error) {
    detail.value = undefined;
    const fallback =
      error instanceof Error
        ? error.message
        : $t('infraTools.codegen.loadFailed');
    const resolved = getErrorMessage(error, fallback).trim();
    loadError.value = resolved.length > 0 ? resolved : fallback;
    notifyError(error, loadError.value);
  } finally {
    loading.value = false;
  }
}

async function validateCurrentStep() {
  if (currentStep.value === 0) {
    if (!basicInfoRef.value) {
      ElMessage.error($t('infraTools.codegen.basicNotReady'));
      return false;
    }
    return await basicInfoRef.value.validate();
  }

  if (currentStep.value === 2) {
    if (!generationInfoRef.value) {
      ElMessage.error($t('infraTools.codegen.generationNotReady'));
      return false;
    }
    return await generationInfoRef.value.validate();
  }

  return true;
}

async function handleNext() {
  if (!wizardRef.value) {
    ElMessage.error($t('infraTools.codegen.stepsNotReady'));
    return;
  }
  const valid = await validateCurrentStep();
  if (!valid) return;

  wizardRef.value.setStep(currentStep.value + 1);
}

function handlePrev() {
  if (!wizardRef.value) {
    ElMessage.error($t('infraTools.codegen.stepsNotReady'));
    return;
  }
  wizardRef.value.setStep(currentStep.value - 1);
}

async function handleBack() {
  await router.push('/infra/codegen');
}

async function handleSubmit() {
  if (!operation.isCurrent()) return;
  if (!canSave.value || !table.value) {
    ElMessage.error(
      loadError.value === ''
        ? $t('infraTools.codegen.detailNotReady')
        : loadError.value,
    );
    return;
  }

  const wizard = wizardRef.value;
  const basicEditor = basicInfoRef.value;
  const columnEditor = columnInfoRef.value;
  const generationEditor = generationInfoRef.value;
  if (!wizard || !basicEditor || !columnEditor || !generationEditor) {
    ElMessage.error($t('infraTools.codegen.editorNotReady'));
    return;
  }

  const target = table.value;
  const basicValid = await basicEditor.validate();
  if (!operation.isCurrent()) return;
  if (!basicValid) {
    wizard.setStep(0);
    return;
  }

  const generationValid = await generationEditor.validate();
  if (!operation.isCurrent()) return;
  if (!generationValid) {
    wizard.setStep(2);
    return;
  }

  const basicValues = await basicEditor.getData();
  if (!operation.isCurrent()) return;
  const generationValues = await generationEditor.getData();
  if (!operation.isCurrent()) return;
  if (target !== table.value) return;
  const columnValues = columnEditor.getData();
  if (!Array.isArray(columnValues) || columnValues.length === 0) {
    ElMessage.error($t('infraTools.codegen.columnsNotReady'));
    wizard.setStep(1);
    return;
  }

  let payload: InfraCodegenApi.CodegenUpdateReqVO;
  try {
    payload = normalizeCodegenUpdatePayload(
      target,
      basicValues,
      generationValues,
      columnValues,
    );
  } catch (error) {
    ElMessage.error(
      error instanceof Error
        ? error.message
        : $t('infraTools.codegen.invalidForm'),
    );
    return;
  }

  const loadingInstance = ElLoading.service({
    fullscreen: true,
    text: $t('ui.actionMessage.updating', [target.tableName]),
  });

  try {
    await updateCodegen(payload, operation.config);
    if (!operation.isCurrent()) return;
    ElMessage.success($t('ui.actionMessage.operationSuccess'));
    await router.push('/infra/codegen');
  } finally {
    loadingInstance.close();
  }
}

onMounted(() => {
  void loadDetail();
});
</script>

<template>
  <Page auto-content-height :title="pageTitle">
    <div v-loading="loading" class="codegen-edit">
      <ElAlert
        v-if="loadError"
        :closable="false"
        :title="loadError"
        show-icon
        type="error"
      />
      <StepWizard
        ref="wizardRef"
        v-model:current="currentStep"
        clickable
        :loading="loading"
        mode="default"
        :show-actions="false"
        :show-step-info="false"
        :steps="steps"
      >
        <template #step-0>
          <BasicInfo ref="basicInfoRef" :table="table" />
        </template>

        <template #step-1>
          <ColumnInfo ref="columnInfoRef" :columns="columns" />
        </template>

        <template #step-2>
          <GenerationInfo
            ref="generationInfoRef"
            :columns="columns"
            :table="table"
          />
        </template>
      </StepWizard>

      <div class="codegen-edit__actions">
        <ElButton @click="handleBack">
          {{ $t('infraTools.codegen.back') }}
        </ElButton>
        <ElButton v-show="!isFirstStep" @click="handlePrev">
          {{ $t('infraTools.codegen.previous') }}
        </ElButton>
        <ElButton v-if="!isLastStep" type="primary" @click="handleNext">
          {{ $t('infraTools.codegen.next') }}
        </ElButton>
        <ElButton
          v-else
          :disabled="!canSave"
          type="primary"
          @click="handleSubmit"
        >
          {{ $t('infraTools.codegen.save') }}
        </ElButton>
      </div>
    </div>
  </Page>
</template>

<style scoped>
.codegen-edit {
  display: flex;
  flex-direction: column;
  gap: 16px;
  min-height: 100%;
  padding: 16px;
}

.codegen-edit__actions {
  display: flex;
  gap: 12px;
  justify-content: flex-end;
  padding-top: 16px;
  border-top: 1px solid var(--el-border-color-lighter);
}
</style>
