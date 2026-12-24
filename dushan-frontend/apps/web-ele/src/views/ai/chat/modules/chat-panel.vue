<script lang="ts" setup>
import type { AiChatApi } from '#/api/ai/chat';
import type { ChatEvent } from '#/services/ai/chat-stream';

import {
  computed,
  nextTick,
  onMounted,
  onScopeDispose,
  ref,
  shallowRef,
} from 'vue';

import { useAccess } from '@vben/access';

import {
  ElAlert,
  ElButton,
  ElCollapse,
  ElCollapseItem,
  ElEmpty,
  ElInput,
  ElOption,
  ElSelect,
  ElTag,
} from 'element-plus';

import {
  approveAction,
  createConversation,
  getAction,
  getMessagePage,
  getOptions,
  getTurn,
  rejectAction,
  streamChat,
} from '#/api/ai/chat';
import { BusinessError } from '#/api/business-error';
import { notifyError } from '#/api/error-feedback';
import { DictTag } from '#/components';
import { DICT_TYPE } from '#/constants/dict-types';
import { $t } from '#/locales';
import { createChatStream, decideOnce } from '#/services/ai/chat-stream';
import { useSessionOperation } from '#/services/session/operation';
import { getSession } from '#/services/session/runtime';
import { createRandomId } from '#/utils/random-id';

import ActionConfirm from './action-confirm.vue';
import ActionPreview from './action-preview.vue';

type Action = AiChatApi.Action;
type Entry = Pick<
  AiChatApi.Message,
  | 'actionId'
  | 'errorCode'
  | 'errorText'
  | 'requestId'
  | 'role'
  | 'state'
  | 'text'
> & {
  action?: Action;
  missedRead?: boolean;
  progress?: 'query' | 'searching' | 'stopping' | 'thinking';
  truncated?: boolean;
  usage?: Extract<ChatEvent, { type: 'usage' }>['data'][];
};
const emit = defineEmits<{
  expired: [];
  ready: [];
  select: [row: Conversation | null];
}>();
const operation = useSessionOperation();
const { hasAccessByCodes } = useAccess();
const canSend = computed(() => hasAccessByCodes(['ai:chat:send']));
const canApprove = computed(
  () =>
    canSend.value &&
    hasAccessByCodes(['ai:chat:confirm']) &&
    !!options.value?.enabled &&
    options.value.mode === 'read_write',
);
const conversation = shallowRef<Conversation>();
const options = shallowRef<AiChatApi.Options>();
const modelId = ref('');
const input = ref('');
const messages = ref<Entry[]>([]);
const list = ref<HTMLElement>();
const reviewing = ref(false);
const checking = ref<InstanceType<typeof ActionConfirm>>();
const loading = ref(false);
const sending = ref(false);
const deciding = ref(false);
const error = ref('');
const moduleDisabled = ref(false);
const more = ref(false);
const stream = shallowRef<ReturnType<typeof createChatStream>>();
const decide = decideOnce();
// Only explicit refusals before the server claims a proposal allow rejection.
const approvalDeniedCodes = new Set([
  901,
  1_004_007, // demo mode, permission denied
  1_009_003_000,
  1_009_003_001,
  1_009_003_002,
  1_009_003_004,
  1_009_003_005, // tool policy
  1_009_005_002, // bound arguments rejected before claim
  1_009_006_000,
  1_009_006_001, // configuration, disabled
]);
let controller = new AbortController();
let page = 0;
const busy = computed(() => loading.value || sending.value || deciding.value);
const unavailable = computed(() => {
  if (!options.value) return null;
  if (!options.value.enabled) return $t('ai.assistantDisabled');
  const { models } = options.value;
  if (conversation.value && !models.some((model) => model.id === modelId.value))
    return $t('ai.disabled');
  return models.length === 0 ? $t('ai.noModels') : null;
});
const blocked = computed(
  () =>
    !options.value?.enabled ||
    !options.value.models.some((model) => model.id === modelId.value) ||
    messages.value.some(
      (item) =>
        item.role === 'assistant' &&
        (item.state === 'running' ||
          item.state === 'waiting' ||
          (item.state === 'unknown' && !!item.actionId && !item.action)),
    ),
);
type Conversation = Pick<
  AiChatApi.Conversation,
  'id' | 'modelId' | 'modelName'
>;
onMounted(() => emit('ready'));
function config() {
  return { ...operation.config, signal: controller.signal };
}
function clear() {
  operation.changeTarget();
  controller.abort();
  stream.value?.stop();
  stream.value = undefined;
  loading.value = sending.value = deciding.value = more.value = false;
  checking.value?.close();
  options.value = undefined;
  moduleDisabled.value = false;
  messages.value = [];
  input.value = error.value = modelId.value = '';
  page = 0;
}
const unsubscribe = getSession().subscribe((next, previous) => {
  if (next.generation !== previous.generation) {
    clear();
    conversation.value = undefined;
    emit('expired');
  }
});
onScopeDispose(() => {
  unsubscribe();
  clear();
});
function bottom() {
  void nextTick(() => {
    if (list.value) list.value.scrollTop = list.value.scrollHeight;
  });
}
async function open(row?: Conversation | null) {
  if (
    !operation.isCurrent() ||
    deciding.value ||
    !hasAccessByCodes(['ai:chat:query'])
  )
    return;
  // 仅无参刷新沿用本次输入，切换对话和关闭抽屉仍清空草稿。
  const draft = row === undefined ? input.value : '';
  clear();
  input.value = draft;
  if (row !== undefined) conversation.value = row === null ? undefined : row;
  controller = new AbortController();
  const current = operation.bindTarget();
  emit('select', conversation.value ?? null);
  loading.value = true;
  let loadingOptions = false;
  try {
    if (conversation.value) {
      modelId.value = conversation.value.modelId;
      await historyPage();
      if (!current()) return;
      bottom();
    }
    loadingOptions = true;
    const data = await getOptions({ ...config(), errorMessageMode: 'form' });
    if (!current()) return;
    options.value = data;
    if (!conversation.value && data.models.length === 1)
      modelId.value = data.models[0]!.id;
  } catch (error_) {
    if (!current()) return;
    if (loadingOptions && error_ instanceof BusinessError) {
      if (error_.code === 404) {
        moduleDisabled.value = true;
        return;
      }
      notifyError(error_);
    }
    error.value =
      conversation.value && page > 0
        ? $t('ai.optionsFailed')
        : $t('ai.loadFailed');
    if (!(error_ instanceof BusinessError)) throw error_;
  } finally {
    if (current() && !conversation.value) loading.value = false;
  }
}
async function ask(text: string, accepted: () => void) {
  if (
    !operation.isCurrent() ||
    !canSend.value ||
    deciding.value ||
    !hasAccessByCodes(['ai:chat:query'])
  )
    return;
  const opening = open(null);
  const current = operation.bindTarget();
  input.value = text;
  accepted();
  await opening;
  if (current()) await send();
}
defineExpose({ ask, open, clear, deciding });
async function historyPage() {
  const current = operation.bindTarget();
  const id = conversation.value!.id;
  loading.value = true;
  try {
    const result = await getMessagePage(
      { conversationId: id, page: page + 1, pageSize: 30 },
      config(),
    );
    if (!current()) return;
    const seen = new Set(
      messages.value.map((item) => item.requestId + item.role),
    );
    const entries: Entry[] = [];
    for (const entry of result.items.toReversed()) {
      const key = entry.requestId + entry.role;
      if (seen.has(key)) continue;
      seen.add(key);
      entries.push(entry);
    }
    // History repeats the turn state and action ID on both messages.
    for (const entry of entries) {
      if (
        entry.role === 'assistant' &&
        entry.actionId &&
        (entry.state === 'waiting' ||
          entry.state === 'failed' ||
          entry.state === 'completed')
      ) {
        const action = await getAction(entry.actionId, config());
        if (!current()) return;
        applyAction(entry, action);
      }
    }
    messages.value.unshift(...entries);
    page++;
    more.value = result.total > messages.value.length;
  } finally {
    if (current()) loading.value = false;
  }
}
function actionTag(state: Action['state']) {
  if (state === 'failed') return 'danger';
  if (state === 'rejected') return 'info';
  if (state === 'succeeded') return 'success';
  return 'warning';
}
function applyAction(item: Entry, action: Action) {
  if (action.state === 'pending' && decide.submitted(action.id)) {
    item.state = 'unknown';
    item.action = undefined;
    return;
  }
  item.action = action;
  item.actionId = action.id;
  item.errorCode = action.errorCode;
  item.errorText = action.errorText;
  switch (action.state) {
    case 'executing':
    case 'pending': {
      item.state = 'waiting';
      break;
    }
    case 'failed':
    case 'not_executed':
    case 'rolled_back': {
      item.state = 'failed';
      break;
    }
    case 'unknown': {
      item.state = 'unknown';
      break;
    }
    default: {
      item.state = 'completed';
    }
  }
}
async function recover(item: Entry) {
  const current = operation.bindTarget();
  const key = {
    conversationId: conversation.value!.id,
    requestId: item.requestId,
  };
  try {
    const turn = await getTurn(key, config());
    if (!current()) return;
    if (
      turn.conversationId !== key.conversationId ||
      turn.requestId !== key.requestId
    )
      throw new Error('Mismatched turn');
    item.progress = undefined;
    item.text = turn.answer;
    item.state = turn.state;
    item.errorCode = turn.errorCode;
    item.errorText = turn.errorText;
    if (turn.action) applyAction(item, turn.action);
  } catch (error_) {
    if (current()) {
      item.state = 'unknown';
      error.value = $t('ai.unknown');
      throw error_;
    }
  }
}
async function receipt(item: Entry, show: boolean) {
  if (busy.value || reviewing.value) return;
  loading.value = true;
  const current = operation.bindTarget();
  try {
    if (!item.actionId) {
      await recover(item);
      return;
    }
    const action = await getAction(item.actionId, config());
    if (!current()) return;
    applyAction(item, action);
    if (show && item.action?.state === 'pending')
      checking.value!.open(action, decide.rejectOnly(action.id));
  } finally {
    if (current()) loading.value = false;
  }
}
async function decision(action: Action, choice: 'approve' | 'reject') {
  const item = messages.value.find(
    (entry) => entry.role === 'assistant' && entry.action?.id === action.id,
  );
  const current = operation.bindTarget();
  if (
    !current() ||
    busy.value ||
    !item ||
    item.action?.state !== 'pending' ||
    !canSend.value ||
    (choice === 'approve' && !canApprove.value) ||
    Date.now() >= Date.parse(action.expiresAt + 'Z')
  )
    return;
  const { id, argumentHash } = action;
  deciding.value = true;
  try {
    const response = decide(id, choice, () =>
      choice === 'approve'
        ? approveAction({ id, argumentHash, decision: choice }, config())
        : rejectAction({ id, argumentHash, decision: choice }, config()),
    );
    if (!response) return;
    const result = await response;
    if (current()) applyAction(item, result);
  } catch (error_) {
    if (!current()) return;
    item.state = 'unknown';
    item.action = undefined;
    if (
      choice === 'approve' &&
      error_ instanceof BusinessError &&
      approvalDeniedCodes.has(error_.code)
    ) {
      decide.denyApproval(id);
    }
    const result = await getAction(id, config());
    if (!current()) return;
    applyAction(item, result);
    if (result.state === 'pending' && error_ instanceof BusinessError) {
      item.errorCode = error_.code;
      item.errorText = error_.message;
    }
  } finally {
    if (current()) {
      deciding.value = false;
      await nextTick();
      checking.value?.close();
    }
  }
}
function receive(item: Entry, event: ChatEvent) {
  const { type, data } = event;
  switch (type) {
    case 'cancelled':
    case 'done': {
      if (type === 'cancelled') item.text = '';
      item.state = data.state;
      break;
    }
    case 'delta': {
      item.text += data.text;
      item.progress = undefined;
      break;
    }
    case 'error': {
      item.text = '';
      item.state = data.state;
      item.errorCode = data.code;
      item.errorText = data.errorText;
      break;
    }
    case 'search': {
      item.text = '';
      item.progress = 'searching';
      break;
    }
    case 'tool_end': {
      item.progress = 'thinking';
      if (data.truncated) item.truncated = true;
      break;
    }
    case 'tool_start': {
      item.text = '';
      item.progress = 'query';
      break;
    }
    case 'usage': {
      item.usage!.push(data);
      break;
    }
    case 'waiting': {
      item.text = '';
      applyAction(item, {
        ...data,
        state: 'pending',
        decision: null,
        outcome: null,
        errorCode: null,
        errorMessage: null,
        errorText: null,
        note: null,
        targetRequestId: null,
      });
      break;
    }
  }
  bottom();
}
function stop() {
  stream.value!.stop();
  messages.value.at(-1)!.progress = 'stopping';
}
async function send() {
  const text = input.value.trim();
  const current = operation.bindTarget();
  if (
    !current() ||
    !canSend.value ||
    !text ||
    busy.value ||
    reviewing.value ||
    blocked.value
  )
    return;
  sending.value = true;
  error.value = '';
  try {
    if (!conversation.value) {
      const model = options.value!.models.find((m) => m.id === modelId.value)!;
      const id = await createConversation(
        { modelId: model.id, requestId: createRandomId() },
        config(),
      );
      if (!current()) return;
      conversation.value = { id, modelId: model.id, modelName: model.name };
      emit('select', conversation.value);
    }
    const key = {
      conversationId: conversation.value.id,
      requestId: createRandomId(),
    };
    const base = {
      requestId: key.requestId,
      errorCode: null,
      errorText: null,
      actionId: null,
    };
    messages.value.push(
      { ...base, text, role: 'user', state: 'completed' },
      {
        ...base,
        text: '',
        role: 'assistant',
        state: 'running',
        progress: 'thinking',
        usage: [],
      },
    );
    input.value = '';
    bottom();
    const item = messages.value.at(-1)!;
    const reader = createChatStream(key, current, (event, step) => {
      if (step.newStep) item.text = '';
      if (step.missedRead) {
        item.missedRead = true;
        item.progress = 'thinking';
      }
      receive(item, event);
    });
    stream.value = reader;
    try {
      await streamChat(
        { ...key, text },
        reader.signal,
        reader.push,
        operation.config,
      );
      reader.finish();
    } catch (error_) {
      if (!current()) return;
      if (error_ instanceof BusinessError) {
        item.state = 'failed';
        item.errorCode = error_.code;
        item.errorText = error_.message;
      } else {
        item.action = undefined;
        item.actionId = null;
        await recover(item);
        return;
      }
    }
    if (current() && reader.signal.aborted) await recover(item);
  } finally {
    if (current()) {
      stream.value = undefined;
      sending.value = false;
      bottom();
    }
  }
}
</script>

<template>
  <div :inert="reviewing" class="flex h-full min-h-0 flex-col">
    <div class="space-y-2 border-b p-4">
      <div class="flex flex-wrap items-center gap-2">
        <DictTag
          v-if="options"
          :type="DICT_TYPE.AI_MODE"
          :value="options.mode"
        />
        <span v-if="conversation" class="min-w-0 flex-1 truncate font-medium">{{
          conversation.modelName
        }}</span>
        <ElSelect
          v-else-if="options"
          v-model="modelId"
          class="min-w-0 flex-1"
          :disabled="busy"
          :placeholder="$t('ai.choose')"
        >
          <ElOption
            v-for="model in options.models"
            :key="model.id"
            :value="model.id"
            :label="`${model.providerName} · ${model.name}`"
          />
        </ElSelect>
        <ElButton
          v-if="conversation && canSend"
          :disabled="busy"
          @click="open(null)"
        >
          {{ $t('ai.newChat') }}
        </ElButton>
      </div>
      <ElAlert
        v-if="moduleDisabled"
        type="info"
        :title="$t('ai.moduleDisabled')"
        :description="$t('ai.moduleDisabledHint')"
        :closable="false"
      />
      <ElAlert
        class="not-last:mb-2!"
        v-if="error"
        type="error"
        :title="error"
        :closable="false"
      />
      <ElButton v-if="error && !options && !loading" @click="open()">
        {{ $t('ai.refresh') }}
      </ElButton>
      <ElAlert
        v-if="unavailable"
        type="warning"
        :title="unavailable"
        :closable="false"
      />
    </div>
    <div
      ref="list"
      v-loading="loading"
      class="min-h-0 flex-1 space-y-4 overflow-y-auto p-4"
    >
      <ElButton v-if="more" :disabled="busy" @click="historyPage">
        {{ $t('ai.earlier') }}
      </ElButton>
      <ElEmpty
        v-if="
          messages.length === 0 && !loading && !moduleDisabled && !unavailable
        "
        :description="$t('ai.startHint')"
      />
      <article
        v-for="item in messages"
        :key="item.requestId + item.role"
        class="space-y-2 wrap-anywhere"
      >
        <div
          class="text-muted-foreground text-xs"
          :class="{ 'text-right': item.role === 'user' }"
        >
          {{ item.role === 'user' ? $t('ai.you') : $t('ai.group') }}
        </div>
        <p v-if="item.missedRead" class="text-muted-foreground text-sm">
          {{ $t('ai.readMissed') }}
        </p>
        <div
          v-if="item.text"
          class="w-fit max-w-[94%] rounded-xl px-3 py-2 leading-6 whitespace-pre-wrap"
          :class="item.role === 'user' ? 'bg-primary/10 ml-auto' : 'bg-muted'"
        >
          {{ item.text }}
        </div>
        <template v-if="item.role === 'assistant'">
          <ElTag v-if="item.state === 'running' && item.progress">
            {{ $t(`ai.${item.progress}`) }}
          </ElTag>
          <ElTag
            v-else-if="item.state === 'failed' && !item.action"
            type="danger"
          >
            {{ $t('ai.failed') }}
          </ElTag>
          <DictTag
            v-else-if="
              item.state !== 'completed' &&
              !item.action &&
              item.state !== 'unknown'
            "
            :type="DICT_TYPE.AI_TURN_STATE"
            :value="item.state"
          />
          <p v-if="item.truncated" class="text-muted-foreground text-xs">
            {{ $t('ai.truncated') }}
          </p>
          <div v-if="item.action" class="space-y-2 rounded-lg border p-3">
            <ElTag :type="actionTag(item.action.state)">
              {{ $t(`ai.state.${item.action.state}`) }}
            </ElTag>
            <div class="font-medium">{{ item.action.summary }}</div>
            <ActionPreview
              v-if="item.action.state === 'pending'"
              :action="item.action"
              :technical="false"
            />
            <ElAlert
              class="not-last:mb-2!"
              v-if="item.action.state === 'succeeded' && item.action.note"
              :title="item.action.note"
              type="info"
              :closable="false"
              show-icon
            />
            <p
              v-if="
                item.action.state === 'pending' &&
                decide.rejectOnly(item.action.id)
              "
            >
              {{ $t('ai.approvalDenied') }}
            </p>
            <p v-if="item.state === 'failed'" class="text-destructive">
              {{
                item.errorText ??
                item.action.errorMessage ??
                $t('ai.failureHint')
              }}
            </p>
            <p v-else-if="item.errorText !== null">{{ item.errorText }}</p>
            <p
              v-if="item.errorCode !== null"
              class="text-muted-foreground text-xs"
            >
              {{ $t('ai.errorCode') }} · {{ item.errorCode }}
            </p>
            <p v-if="item.action.state === 'failed'">{{ $t('ai.askAgain') }}</p>
            <p v-if="item.action.targetRequestId" class="text-xs">
              {{ $t('ai.reference') }} · {{ item.action.targetRequestId }}
            </p>
            <ElCollapse v-if="item.action.state !== 'pending'">
              <ElCollapseItem :title="$t('ai.details')">
                <ActionPreview :action="item.action" technical />
              </ElCollapseItem>
            </ElCollapse>
            <ElButton
              v-if="item.action.state === 'pending'"
              type="primary"
              :disabled="busy"
              @click="receipt(item, true)"
            >
              {{ $t('ai.checkChanges') }}
            </ElButton>
          </div>
          <ElAlert
            class="not-last:mb-2!"
            v-if="item.state === 'unknown'"
            type="warning"
            show-icon
            :title="$t('ai.unknown')"
            :closable="false"
          />
          <p
            v-if="item.state === 'failed' && !item.action"
            class="text-destructive"
          >
            {{ item.errorText ?? $t('ai.failureHint') }}
          </p>
          <p v-else-if="!item.action && item.errorText !== null">
            {{ item.errorText }}
          </p>
          <p
            v-if="!item.action && item.errorCode !== null"
            class="text-muted-foreground text-xs"
          >
            {{ $t('ai.errorCode') }} · {{ item.errorCode }}
          </p>
          <ElButton
            v-if="
              !sending &&
              (item.state === 'running' ||
                item.state === 'unknown' ||
                item.action?.state === 'executing' ||
                (item.actionId && !item.action))
            "
            :disabled="busy"
            @click="receipt(item, true)"
          >
            {{
              item.actionId && !item.action && item.state !== 'unknown'
                ? $t('ai.details')
                : $t('ai.receipt')
            }}
          </ElButton>
          <ElCollapse v-if="item.usage?.length">
            <ElCollapseItem :title="$t('ai.metered', [item.usage.length])">
              <div v-for="step in item.usage" :key="step.step" class="mt-1">
                <DictTag :type="DICT_TYPE.AI_USAGE_METER" :value="step.meter" />
                {{
                  $t('ai.tokens', [
                    step.inputTokens ?? '—',
                    step.outputTokens ?? '—',
                  ])
                }}
              </div>
            </ElCollapseItem>
          </ElCollapse>
        </template>
      </article>
    </div>
    <div v-if="canSend" class="space-y-2 border-t p-4">
      <ElInput
        v-model="input"
        type="textarea"
        :autosize="{ minRows: 2, maxRows: 5 }"
        resize="none"
        :maxlength="4000"
        :placeholder="$t('ai.ask')"
        :disabled="busy || blocked"
        @keydown.ctrl.enter.prevent="send"
      />
      <div class="flex items-center justify-between gap-2">
        <span class="text-muted-foreground text-xs">{{
          $t(sending ? 'ai.closeHint' : 'ai.approvalHint')
        }}</span>
        <ElButton v-if="stream" :disabled="stream.signal.aborted" @click="stop">
          {{ $t('ai.stop') }}
        </ElButton>
        <ElButton
          v-else
          type="primary"
          :disabled="busy || !input.trim() || blocked"
          @click="send"
        >
          {{ $t('ai.send') }}
        </ElButton>
      </div>
    </div>
  </div>

  <ActionConfirm
    ref="checking"
    @open-change="reviewing = $event"
    :busy="deciding"
    :approve="canApprove"
    :reject="canSend"
    @decide="decision"
  />
</template>
