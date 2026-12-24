<script setup lang="ts">
import type { FormInstance, FormRules } from 'element-plus';

import type { ProfileApi } from '#/api/core/profile';

import { computed, ref, watch } from 'vue';

import {
  ElButton,
  ElForm,
  ElFormItem,
  ElInput,
  ElMessage,
  ElRadioButton,
  ElRadioGroup,
  ElTag,
} from 'element-plus';

import { updateUserProfile } from '#/api/core/profile';
import { DICT_TYPE } from '#/constants/dict-types';
import { $t } from '#/locales';
import { useDictionary } from '#/services/dictionary/context';
import { useSessionOperation } from '#/services/session/operation';

const props = defineProps<{
  profile?: ProfileApi.UserProfileRespVO;
}>();

const emit = defineEmits<{
  success: [];
}>();

const operation = useSessionOperation();

interface ProfileBaseForm {
  address: string;
  bio: string;
  email: string;
  mobile: string;
  nickname: string;
  sex?: number;
  skills: string[];
  tags: string[];
  username: string;
}

const dictionary = useDictionary();
const formRef = ref<FormInstance>();
const newSkillName = ref('');
const newTagName = ref('');
const sexOptions = computed(() =>
  dictionary.getDictOptions(DICT_TYPE.SYSTEM_USER_SEX, 'number'),
);
const formData = ref<ProfileBaseForm>({
  address: '',
  bio: '',
  email: '',
  mobile: '',
  nickname: '',
  sex: undefined,
  skills: [],
  tags: [],
  username: '',
});

const rules: FormRules<ProfileBaseForm> = {
  nickname: [
    {
      message: $t('page.profile.nicknameRequired'),
      required: true,
      trigger: 'blur',
    },
  ],
};

function toCleanString(value: string) {
  const text = value.trim();
  return text === '' ? null : text;
}

function toCleanList(values: string[]) {
  return values.map((item) => item.trim()).filter(Boolean);
}

function sameStringList(left: string[], right: string[]): boolean {
  if (left.length !== right.length) return false;
  return left.every((item, index) => item === right[index]);
}

function addUnique(values: string[], value: string) {
  const text = value.trim();
  if (text && !values.includes(text)) {
    values.push(text);
  }
}

function removeTag(tag: string) {
  formData.value.tags = formData.value.tags.filter((item) => item !== tag);
}

function addTag() {
  addUnique(formData.value.tags, newTagName.value);
  newTagName.value = '';
}

function removeSkill(skill: string) {
  formData.value.skills = formData.value.skills.filter(
    (item) => item !== skill,
  );
}

function addSkill() {
  addUnique(formData.value.skills, newSkillName.value);
  newSkillName.value = '';
}

async function handleSubmit() {
  if (!operation.isCurrent()) return;
  const form = formRef.value;
  if (!form) {
    ElMessage.error($t('page.profile.formUnavailable'));
    return;
  }
  const initial = props.profile;
  if (!initial) {
    ElMessage.error($t('page.profile.profileUnavailable'));
    return;
  }
  if (!(await form.validate(() => undefined))) return;
  if (!operation.isCurrent()) return;

  const data: ProfileApi.UserProfileUpdateReqVO = {};
  const nextNickname = formData.value.nickname.trim();
  if (nextNickname !== initial.nickname) {
    data.nickname = nextNickname;
  }

  for (const field of ['address', 'bio'] as const) {
    const nextVal = toCleanString(formData.value[field]);
    const prevRaw = initial[field];
    const prevVal =
      typeof prevRaw === 'string' && prevRaw.trim() !== ''
        ? prevRaw.trim()
        : null;
    if (nextVal !== prevVal) {
      data[field] = nextVal;
    }
  }

  const nextSex = formData.value.sex === undefined ? null : formData.value.sex;
  const prevSex =
    initial.sex === undefined || initial.sex === null ? null : initial.sex;
  if (nextSex !== null && nextSex !== prevSex) {
    data.sex = nextSex;
  }

  const nextSkills = toCleanList(formData.value.skills);
  const prevSkills = Array.isArray(initial.skills)
    ? toCleanList(initial.skills)
    : [];
  if (!sameStringList(nextSkills, prevSkills)) {
    data.skills = nextSkills;
  }

  const nextTags = toCleanList(formData.value.tags);
  const prevTags = Array.isArray(initial.tags) ? toCleanList(initial.tags) : [];
  if (!sameStringList(nextTags, prevTags)) {
    data.tags = nextTags;
  }

  if (Object.keys(data).length === 0) {
    ElMessage.info($t('page.profile.noChanges'));
    return;
  }

  await updateUserProfile(data, operation.config);
  if (!operation.isCurrent()) return;
  ElMessage.success($t('ui.actionMessage.operationSuccess'));
  emit('success');
}

watch(
  () => props.profile,
  (profile) => {
    if (!profile) {
      return;
    }
    formData.value = {
      address: profile.address ?? '',
      bio: profile.bio ?? '',
      email: profile.email ?? '',
      mobile: profile.mobile ?? '',
      nickname: profile.nickname,
      sex: profile.sex ?? undefined,
      skills: [...(profile.skills ?? [])],
      tags: [...(profile.tags ?? [])],
      username: profile.username,
    };
  },
  { immediate: true },
);
</script>

<template>
  <ElForm
    ref="formRef"
    :model="formData"
    :rules="rules"
    class="max-w-5xl"
    label-position="top"
  >
    <div class="grid grid-cols-1 gap-x-6 md:grid-cols-2">
      <ElFormItem :label="$t('page.profile.username')" prop="username">
        <ElInput v-model="formData.username" disabled />
      </ElFormItem>

      <ElFormItem :label="$t('page.profile.nickname')" prop="nickname">
        <ElInput v-model="formData.nickname" maxlength="30" show-word-limit />
      </ElFormItem>

      <ElFormItem :label="$t('page.profile.mobile')" prop="mobile">
        <ElInput v-model="formData.mobile" disabled />
      </ElFormItem>

      <ElFormItem :label="$t('page.profile.email')" prop="email">
        <ElInput v-model="formData.email" disabled />
      </ElFormItem>

      <ElFormItem :label="$t('page.profile.address')" prop="address">
        <ElInput
          v-model="formData.address"
          clearable
          maxlength="255"
          show-word-limit
        />
      </ElFormItem>
    </div>

    <ElFormItem :label="$t('page.profile.gender')" prop="sex">
      <ElRadioGroup v-model="formData.sex">
        <ElRadioButton
          v-for="option in sexOptions"
          :key="String(option.value)"
          :value="option.value"
        >
          {{ option.label }}
        </ElRadioButton>
      </ElRadioGroup>
    </ElFormItem>

    <ElFormItem :label="$t('page.profile.bio')" prop="bio">
      <ElInput
        v-model="formData.bio"
        maxlength="500"
        :rows="4"
        show-word-limit
        type="textarea"
      />
    </ElFormItem>

    <ElFormItem :label="$t('page.profile.skills')" prop="skills">
      <div class="flex flex-wrap items-center gap-2">
        <ElTag
          v-for="skill in formData.skills"
          :key="skill"
          closable
          type="success"
          @close="removeSkill(skill)"
        >
          {{ skill }}
        </ElTag>
        <ElInput
          v-model="newSkillName"
          class="w-40"
          clearable
          @keyup.enter="addSkill"
        />
        <ElButton @click="addSkill">{{ $t('page.profile.add') }}</ElButton>
      </div>
    </ElFormItem>

    <ElFormItem :label="$t('page.profile.tags')" prop="tags">
      <div class="flex flex-wrap items-center gap-2">
        <ElTag
          v-for="tag in formData.tags"
          :key="tag"
          closable
          @close="removeTag(tag)"
        >
          {{ tag }}
        </ElTag>
        <ElInput
          v-model="newTagName"
          class="w-40"
          clearable
          @keyup.enter="addTag"
        />
        <ElButton @click="addTag">{{ $t('page.profile.add') }}</ElButton>
      </div>
    </ElFormItem>

    <ElFormItem>
      <ElButton type="primary" @click="handleSubmit">
        {{ $t('page.profile.save') }}
      </ElButton>
    </ElFormItem>
  </ElForm>
</template>
