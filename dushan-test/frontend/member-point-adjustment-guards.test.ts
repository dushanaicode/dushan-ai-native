import type { SessionSnapshot } from '#/services/session/coordinator';

import { createApp, h, nextTick } from 'vue';

import { useUserStore } from '@vben/stores';

import { createPinia, setActivePinia } from 'pinia';
import {
  afterAll,
  assert,
  beforeEach,
  describe,
  expect,
  it,
  onTestFinished,
  vi,
} from 'vitest';

import { initComponentAdapter } from '#/adapter/component';
import { initSetupVbenForm } from '#/adapter/form';
import { BusinessError } from '#/api/business-error';
import {
  getMemberUserPointAdjustment,
  updateMemberUserPoint,
} from '#/api/member/user';
import { setupI18n } from '#/locales';
import * as randomId from '#/utils/random-id';
import MemberUserPointForm from '#/views/member/user/modules/point-form.vue';

import { FormApi } from '../../dushan-frontend/packages/@core/ui-kit/form-ui/src/form-api';
import { useVbenModal } from '../../dushan-frontend/packages/effects/common-ui/src';

const client = vi.hoisted(() => ({
  delete: vi.fn(),
  get: vi.fn(),
  post: vi.fn(),
  put: vi.fn(),
}));
vi.mock('#/api/request', () => ({ requestClient: client }));
const session = vi.hoisted(() => ({
  capture: vi.fn<() => SessionSnapshot>(),
}));
vi.mock('#/services/session/runtime', () => ({ getSession: () => session }));

const WAIT_TIMEOUT = 5_000;

const sampleMemberA = {
  areaId: null,
  areaName: null,
  avatar: null,
  birthday: null,
  createTime: '2026-12-01T00:00:00',
  email: null,
  experience: 80,
  groupId: null,
  groupName: null,
  id: '2001',
  levelId: null,
  levelName: null,
  loginDate: null,
  loginIp: null,
  mark: null,
  mobile: '13800138001',
  name: '渡山一号',
  nickname: '渡山一号',
  point: 120,
  registerIp: null,
  registerTerminal: 20,
  sex: 1,
  status: 1,
  tagIds: [],
  tagNames: [],
  username: 'member_2001',
};

const sampleMemberB = {
  ...sampleMemberA,
  id: '2002',
  mobile: '13800138002',
  name: '渡山二号',
  nickname: '渡山二号',
  point: 200,
  username: 'member_2002',
};

function makeOperator(userId: string) {
  return {
    avatar: '',
    realName: `操作员${userId}`,
    roles: ['admin'],
    userId,
    username: `op_${userId}`,
  };
}

function findButton(label: string) {
  return [...document.querySelectorAll<HTMLButtonElement>('button')].find(
    (btn) => btn.textContent?.includes(label),
  );
}

async function mountPointModal(options: {
  noPinia?: boolean;
  onSuccess?: ReturnType<typeof vi.fn>;
  operatorId: string;
}) {
  await initComponentAdapter();
  await initSetupVbenForm();
  const pinia = createPinia();
  setActivePinia(pinia);
  const userStore = useUserStore(pinia);
  userStore.setUserInfo(makeOperator(options.operatorId));

  const onSuccess = options.onSuccess ?? vi.fn();
  const [Modal, modal] = useVbenModal({
    connectedComponent: MemberUserPointForm,
  });
  const app = createApp({
    render: () => h(Modal, { onSuccess }),
  });
  if (options.noPinia) {
    setActivePinia(undefined);
  } else {
    app.use(pinia);
  }
  await setupI18n(app);
  const host = document.createElement('div');
  document.body.append(host);
  app.mount(host);
  onTestFinished(() => {
    app.unmount();
    host.remove();
  });
  return { host, modal, onSuccess, pinia, userStore };
}

function captureForms() {
  const captured: FormApi[] = [];
  const origSetValues = FormApi.prototype.setValues;
  const spy = vi
    .spyOn(FormApi.prototype, 'setValues')
    .mockImplementation(function (this: FormApi, ...args) {
      if (!captured.includes(this)) captured.push(this);
      return origSetValues.apply(this, args);
    });
  onTestFinished(() => spy.mockRestore());
  return captured;
}

beforeEach(() => {
  vi.clearAllMocks();
  session.capture.mockReturnValue({
    generation: 'first',
    token: 'active',
    userId: '1001',
  });
  localStorage.clear();
  sessionStorage.clear();
});

afterAll(() => vi.dynamicImportSettled(), 60_000);

describe('会员积分调账接口严格解码', () => {
  it('写接口仅接受严格等于 true 的结果，拒绝 false 或其他非 true 返回值', async () => {
    client.put.mockResolvedValueOnce(true);
    await expect(
      updateMemberUserPoint({ bizId: 'adj-ok', id: '2001', changePoint: 10 }),
    ).resolves.toBe(true);

    for (const badResult of [false, null, undefined, 1, 'true', {}]) {
      client.put.mockResolvedValueOnce(badResult);
      await expect(
        updateMemberUserPoint({
          bizId: 'adj-bad',
          id: '2001',
          changePoint: 10,
        }),
      ).rejects.toThrow();
    }
  });

  it('查账接口严格校验 settled 布尔类型、同业务键、已落账关键字段及未落账空字段契约', async () => {
    // 合法已落账（含 totalPoint 为 0 的边界）
    client.get.mockResolvedValueOnce({
      action: 2,
      bizId: 'adj-settled-zero',
      createTime: '2026-12-15T10:00:00',
      point: -120,
      recordId: '9001',
      settled: true,
      totalPoint: 0,
      userId: '2001',
    });
    await expect(
      getMemberUserPointAdjustment({
        bizId: 'adj-settled-zero',
        userId: '2001',
      }),
    ).resolves.toEqual({
      action: 2,
      bizId: 'adj-settled-zero',
      createTime: '2026-12-15T10:00:00',
      point: -120,
      recordId: '9001',
      settled: true,
      totalPoint: 0,
      userId: '2001',
    });

    // 合法未落账（契约允许为空的字段为 null）
    client.get.mockResolvedValueOnce({
      action: null,
      bizId: 'adj-unsettled-ok',
      createTime: null,
      point: null,
      recordId: null,
      settled: false,
      totalPoint: null,
      userId: null,
    });
    await expect(
      getMemberUserPointAdjustment({
        bizId: 'adj-unsettled-ok',
        userId: '2001',
      }),
    ).resolves.toEqual({
      action: null,
      bizId: 'adj-unsettled-ok',
      createTime: null,
      point: null,
      recordId: null,
      settled: false,
      totalPoint: null,
      userId: null,
    });

    // 各类异常载荷必须抛错
    const invalidPayloads: unknown[] = [
      null,
      {},
      { bizId: 'adj-check', settled: 'true' },
      { bizId: 'adj-check', settled: 1 },
      // 业务键不符（未落账）
      {
        action: null,
        bizId: 'other-key',
        createTime: null,
        point: null,
        recordId: null,
        settled: false,
        totalPoint: null,
        userId: null,
      },
      // 未落账却携带非空记录字段
      {
        action: null,
        bizId: 'adj-check',
        createTime: null,
        point: 50,
        recordId: null,
        settled: false,
        totalPoint: null,
        userId: null,
      },
      // 已落账但业务键和会员不符
      {
        action: 1,
        bizId: 'other-key',
        createTime: '2026-12-15T10:00:00',
        point: 50,
        recordId: '9002',
        settled: true,
        totalPoint: 170,
        userId: '9999',
      },
      // 已落账但会员不符
      {
        action: 1,
        bizId: 'adj-check',
        createTime: '2026-12-15T10:00:00',
        point: 50,
        recordId: '9002',
        settled: true,
        totalPoint: 170,
        userId: '9999',
      },
      // 已落账但缺少流水编号
      {
        action: 1,
        bizId: 'adj-check',
        createTime: '2026-12-15T10:00:00',
        point: 50,
        recordId: null,
        settled: true,
        totalPoint: 170,
        userId: '2001',
      },
      // 已落账但余额字段类型非法
      {
        action: 1,
        bizId: 'adj-check',
        createTime: '2026-12-15T10:00:00',
        point: 50,
        recordId: '9002',
        settled: true,
        totalPoint: '170',
        userId: '2001',
      },
    ];

    for (const payload of invalidPayloads) {
      client.get.mockResolvedValueOnce(payload);
      await expect(
        getMemberUserPointAdjustment({ bizId: 'adj-check', userId: '2001' }),
      ).rejects.toThrow();
    }
  });
});

describe('积分调账点选会员与详情核对', () => {
  const { id: selectedId, ...missingId } = sampleMemberA;

  it.each([
    ['错号', sampleMemberB],
    ['缺号', missingId],
    ['空详情', null],
  ] as const)(
    '%s时不回填、不生成业务键，强制确认也不写入',
    async (reason, detail) => {
      const forms = captureForms();
      const mount = vi.spyOn(FormApi.prototype, 'mount');
      const generate = vi.spyOn(randomId, 'createRandomId');
      onTestFinished(() => {
        mount.mockRestore();
        generate.mockRestore();
        client.put.mockReset();
      });
      const { modal, onSuccess } = await mountPointModal({
        operatorId: 'op-invalid-' + reason,
      });
      client.get.mockResolvedValueOnce(detail);
      client.put.mockResolvedValue(true);
      modal.setData({ id: selectedId }).open();
      await vi.dynamicImportSettled();
      await vi.waitFor(
        () => {
          expect(client.get).toHaveBeenCalledExactlyOnceWith(
            '/member/user/get',
            expect.objectContaining({ params: { id: selectedId } }),
          );
          expect(mount).toHaveBeenCalledOnce();
          expect(modal.state.submitting).toBe(false);
        },
        { timeout: WAIT_TIMEOUT },
      );

      expect.soft(forms).toHaveLength(0);
      expect.soft(modal.state.confirmDisabled).toBe(true);
      expect.soft(document.body.textContent).toContain('加载会员详情失败');
      // 从实际挂载的表单输入合法变动值，直接触发确认，绕过按钮禁用态。
      const form = mount.mock.contexts[0];
      assert.instanceOf(form, FormApi);
      await form.setFieldValue('changePoint', 50);
      await nextTick();
      modal.onConfirm();
      await vi.dynamicImportSettled();
      await nextTick();
      expect.soft(client.put).not.toHaveBeenCalled();
      expect.soft(onSuccess).not.toHaveBeenCalled();
      expect.soft(generate).not.toHaveBeenCalled();
      expect(findButton('核对调账结果')).toBeUndefined();
    },
  );

  it('同号详情按点选会员回填并仅向该会员调账一次', async () => {
    const forms = captureForms();
    const { modal, onSuccess } = await mountPointModal({
      operatorId: 'op-selected',
    });
    client.get.mockResolvedValueOnce(sampleMemberA);
    client.put.mockResolvedValueOnce(true);
    modal.setData({ id: selectedId }).open();
    await vi.dynamicImportSettled();
    await vi.waitFor(() => expect(modal.state.confirmDisabled).toBe(false), {
      timeout: WAIT_TIMEOUT,
    });
    expect(client.get).toHaveBeenCalledExactlyOnceWith(
      '/member/user/get',
      expect.objectContaining({ params: { id: selectedId } }),
    );
    const form = forms[0]!;
    expect(await form.getValues()).toMatchObject({
      currentPoint: String(sampleMemberA.point),
      id: selectedId,
    });
    await form.setFieldValue('changePoint', 50);
    await nextTick();
    modal.onConfirm();
    await vi.waitFor(() => expect(onSuccess).toHaveBeenCalledOnce(), {
      timeout: WAIT_TIMEOUT,
    });
    expect(client.put).toHaveBeenCalledExactlyOnceWith(
      '/member/user/update-point',
      {
        bizId: expect.stringMatching(/^adj-[0-9a-f]{32}$/),
        id: selectedId,
        changePoint: 50,
      },
      expect.objectContaining({ errorMessageMode: 'form' }),
    );
  });
});

describe('调账操作者、会话及待核提示', () => {
  async function openAdjustment(operatorId: string) {
    client.get.mockResolvedValue(sampleMemberA);
    const forms = captureForms();
    const mounted = await mountPointModal({ operatorId });
    const open = async () => {
      mounted.modal.setData({ id: sampleMemberA.id }).open();
      await vi.dynamicImportSettled();
      await vi.waitFor(
        () => expect(mounted.modal.state.confirmDisabled).toBe(false),
        { timeout: WAIT_TIMEOUT },
      );
      return forms.at(-1)!;
    };
    const form = await open();
    await form.setFieldValue('changePoint', 50);
    return { ...mounted, open };
  }

  it.each(['无 Pinia', '无用户', '空白编号', '无登录凭据', '无会话代次'])(
    '%s 时禁止读取会员和发起调账',
    async (reason) => {
      client.get.mockResolvedValue(sampleMemberA);
      const forms = captureForms();
      const { modal, userStore } = await mountPointModal({
        noPinia: reason === '无 Pinia',
        operatorId: reason === '空白编号' ? '   ' : 'op-missing',
      });
      if (reason === '无用户') userStore.setUserInfo(null);
      if (reason === '无登录凭据') {
        session.capture.mockReturnValue({
          generation: 'first',
          token: null,
          userId: null,
        });
      }
      if (reason === '无会话代次') {
        session.capture.mockReturnValue({
          generation: '',
          token: 'active',
          userId: '1001',
        });
      }
      modal.setData({ id: sampleMemberA.id }).open();
      await vi.dynamicImportSettled();
      await nextTick();
      modal.onConfirm();
      await nextTick();
      expect(client.get).not.toHaveBeenCalled();
      expect(client.put).not.toHaveBeenCalled();
      expect(forms).toHaveLength(0);
      expect(modal.state.confirmDisabled).toBe(true);
      expect(document.body.textContent).toContain('操作者或登录会话');
    },
  );

  it('详情返回前发生重登时不得装载旧表单或启用确认', async () => {
    const forms = captureForms();
    const { modal } = await mountPointModal({ operatorId: 'op-before-load' });
    client.get.mockImplementationOnce(async () => {
      session.capture.mockReturnValue({
        generation: 'second',
        token: 'next',
        userId: '1001',
      });
      return sampleMemberA;
    });
    modal.setData({ id: sampleMemberA.id }).open();
    await vi.dynamicImportSettled();
    expect(client.get).toHaveBeenCalledExactlyOnceWith('/member/user/get', {
      __session: { generation: 'first', token: 'active', userId: '1001' },
      errorMessageMode: 'form',
      params: { id: sampleMemberA.id },
      signal: expect.any(AbortSignal),
    });
    expect(forms).toHaveLength(0);
    expect(modal.state.confirmDisabled).toBe(true);
    expect(client.put).not.toHaveBeenCalled();
  });

  it('同人重登使旧提交失效，表单校验中切换会话也不能写入', async () => {
    const { modal, open } = await openAdjustment('op-before-write');
    session.capture.mockReturnValue({
      generation: 'second',
      token: 'next',
      userId: '1001',
    });
    modal.onConfirm();
    await vi.dynamicImportSettled();
    expect(client.put).not.toHaveBeenCalled();
    expect(modal.state.confirmDisabled).toBe(true);

    await modal.close();
    const form = await open();
    await form.setFieldValue('changePoint', 50);
    const originalValidate = form.validate.bind(form);
    const validate = vi
      .spyOn(form, 'validate')
      .mockImplementationOnce(async () => {
        const result = await originalValidate();
        session.capture.mockReturnValue({
          generation: 'third',
          token: 'new',
          userId: '1001',
        });
        return result;
      });
    onTestFinished(() => validate.mockRestore());
    modal.onConfirm();
    await vi.waitFor(() => expect(modal.state.confirmDisabled).toBe(true), {
      timeout: WAIT_TIMEOUT,
    });
    expect(validate).toHaveBeenCalledOnce();
    expect(client.put).not.toHaveBeenCalled();
  });

  it('旧会话迟到的写成功不释放待核键，重开后仅当前代能按原键同额核对', async () => {
    const { modal, onSuccess, open } = await openAdjustment('op-late-write');
    client.put.mockImplementationOnce(async () => {
      session.capture.mockReturnValue({
        generation: 'second',
        token: 'next',
        userId: '1001',
      });
      return true;
    });
    modal.onConfirm();
    await vi.waitFor(() => expect(client.put).toHaveBeenCalledOnce(), {
      timeout: WAIT_TIMEOUT,
    });
    expect(onSuccess).not.toHaveBeenCalled();
    const { bizId } = client.put.mock.calls[0]![1];
    await modal.close();
    const form = await open();
    expect((await form.getValues()).changePoint).toBe(50);
    expect(document.body.textContent).toContain(bizId);

    session.capture.mockReturnValue({
      generation: 'third',
      token: 'new',
      userId: '1001',
    });
    findButton('核对调账结果')!.click();
    await nextTick();
    expect(client.get).toHaveBeenCalledTimes(2);
    await modal.close();
    await open();
    client.get.mockResolvedValueOnce({
      action: 1,
      bizId,
      createTime: '2026-12-15T00:00:00',
      point: 50,
      recordId: '9001',
      settled: true,
      totalPoint: 170,
      userId: sampleMemberA.id,
    });
    findButton('核对调账结果')!.click();
    await vi.waitFor(() => expect(onSuccess).toHaveBeenCalledOnce(), {
      timeout: WAIT_TIMEOUT,
    });
    expect(client.get).toHaveBeenLastCalledWith(
      '/member/user/point-adjustment',
      {
        __session: { generation: 'third', token: 'new', userId: '1001' },
        errorMessageMode: 'form',
        params: { bizId, userId: sampleMemberA.id },
        signal: expect.any(AbortSignal),
      },
    );
    expect(client.put).toHaveBeenCalledOnce();
  });

  it('核对期间更换操作者时不能确认旧记录或释放其待核键', async () => {
    const { modal, onSuccess, open, userStore } =
      await openAdjustment('op-first');
    client.put.mockRejectedValueOnce(new Error('timeout'));
    modal.onConfirm();
    await vi.waitFor(() => expect(findButton('核对调账结果')).toBeTruthy(), {
      timeout: WAIT_TIMEOUT,
    });
    const { bizId } = client.put.mock.calls[0]![1];
    client.get.mockImplementationOnce(async () => {
      userStore.setUserInfo(makeOperator('op-second'));
      return {
        action: 1,
        bizId,
        createTime: '2026-12-15T00:00:00',
        point: 50,
        recordId: '9001',
        settled: true,
        totalPoint: 170,
        userId: sampleMemberA.id,
      };
    });
    findButton('核对调账结果')!.click();
    await vi.dynamicImportSettled();
    expect(client.get).toHaveBeenCalledTimes(2);
    expect(onSuccess).not.toHaveBeenCalled();
    expect(document.body.textContent).not.toContain(bizId);
    await modal.close();
    userStore.setUserInfo(makeOperator('op-first'));
    await open();
    expect(document.body.textContent).toContain(bizId);
    expect(client.put).toHaveBeenCalledOnce();
  });

  it.each(['业务异常', '类型异常'])(
    '%s 原文不进入写入或核对提示，重开仍按原键同额重试',
    async (kind) => {
      const marker = 'UPSTREAM_PRIVATE_MARKER';
      const error =
        kind === '业务异常'
          ? new BusinessError(
              { code: 409, data: null, error: null, message: marker },
              { url: '/member/user/update-point' },
            )
          : new TypeError(marker);
      const { modal, onSuccess, open } = await openAdjustment('op-' + kind);
      client.put.mockRejectedValueOnce(error);
      modal.onConfirm();
      await vi.waitFor(() => expect(findButton('核对调账结果')).toBeTruthy(), {
        timeout: WAIT_TIMEOUT,
      });
      const payload = client.put.mock.calls[0]![1];
      expect.soft(document.body.textContent).not.toContain(marker);
      if (kind === '业务异常') {
        expect.soft(document.body.textContent).toContain('409');
      }
      await modal.close();
      await open();
      expect.soft(document.body.textContent).not.toContain(marker);
      client.get.mockRejectedValueOnce(error);
      findButton('核对调账结果')!.click();
      await vi.waitFor(
        () => expect(document.body.textContent).toContain('核对调账结果失败'),
        { timeout: WAIT_TIMEOUT },
      );
      expect.soft(document.body.textContent).not.toContain(marker);
      await modal.close();
      await open();
      expect.soft(document.body.textContent).not.toContain(marker);
      expect(document.body.textContent).toContain(payload.bizId);
      expect(onSuccess).not.toHaveBeenCalled();
      session.capture.mockReturnValue({
        generation: 'first',
        token: 'refreshed',
        userId: '1001',
      });
      client.put.mockResolvedValueOnce(true);
      modal.onConfirm();
      await vi.waitFor(() => expect(onSuccess).toHaveBeenCalledOnce(), {
        timeout: WAIT_TIMEOUT,
      });
      expect(client.put).toHaveBeenLastCalledWith(
        '/member/user/update-point',
        payload,
        {
          __session: {
            generation: 'first',
            token: 'refreshed',
            userId: '1001',
          },
          errorMessageMode: 'form',
        },
      );
    },
  );
});

describe('会员调积分弹窗异常回包、跨开关保留业务键与终态释放', () => {
  it.each([
    ['查账缺少 settled 字段', 'missing'],
    ['查账返回业务键和会员不符的错单', 'mismatch'],
    ['写接口返回 false', 'false-write'],
  ] as const)(
    '%s时留在未知态，不发成功事件且不放开换键',
    async (_label, mode) => {
      client.get.mockImplementation(async (url: string) => {
        if (url === '/member/user/get') return sampleMemberA;
        if (url === '/member/user/point-adjustment') {
          if (mode === 'missing') {
            return {};
          }
          return {
            action: 1,
            bizId: 'other-biz-id',
            createTime: '2026-12-15T00:00:00',
            point: 50,
            recordId: '9001',
            settled: true,
            totalPoint: 170,
            userId: '2002',
          };
        }
        throw new Error(`unexpected GET ${url}`);
      });

      if (mode === 'false-write') {
        client.put.mockResolvedValueOnce(false);
      } else {
        client.put.mockRejectedValueOnce(new Error('timeout'));
      }

      const forms = captureForms();
      const { modal, onSuccess } = await mountPointModal({
        operatorId: `op-case-${mode}`,
      });

      modal.setData({ id: sampleMemberA.id }).open();
      await vi.dynamicImportSettled();
      await vi.waitFor(() => expect(forms.length).toBeGreaterThan(0), {
        timeout: WAIT_TIMEOUT,
      });
      await vi.waitFor(() => expect(modal.state.confirmDisabled).toBe(false), {
        timeout: WAIT_TIMEOUT,
      });

      await forms[0]!.setFieldValue('changePoint', 50);
      await nextTick();
      modal.onConfirm();
      await vi.waitFor(() => expect(client.put).toHaveBeenCalledTimes(1), {
        timeout: WAIT_TIMEOUT,
      });
      await vi.waitFor(() => expect(findButton('核对调账结果')).toBeTruthy(), {
        timeout: WAIT_TIMEOUT,
      });
      const firstBizId = (client.put.mock.calls[0]![1] as { bizId: string })
        .bizId;

      if (mode !== 'false-write') {
        findButton('核对调账结果')!.click();
        await vi.waitFor(() => expect(client.get).toHaveBeenCalledTimes(2), {
          timeout: WAIT_TIMEOUT,
        });
        await vi.waitFor(
          () => expect(document.body.textContent).toContain('核对调账结果失败'),
          { timeout: WAIT_TIMEOUT },
        );
      }

      await nextTick();
      expect(findButton('重新填写')).toBeUndefined();
      expect(onSuccess).not.toHaveBeenCalled();

      // 尝试改额重发必须被拦截，不得换键发包
      await forms[0]!.setFieldValue('changePoint', 80);
      await nextTick();
      modal.onConfirm();
      await vi.dynamicImportSettled();
      await nextTick();
      expect(client.put).toHaveBeenCalledTimes(1);

      // 原金额重试仍复用原业务键
      client.put.mockRejectedValueOnce(new Error('still failing'));
      await forms[0]!.setFieldValue('changePoint', 50);
      await nextTick();
      modal.onConfirm();
      await vi.waitFor(() => expect(client.put).toHaveBeenCalledTimes(2), {
        timeout: WAIT_TIMEOUT,
      });
      expect(client.put.mock.calls[1]![1]).toEqual({
        bizId: firstBizId,
        id: sampleMemberA.id,
        changePoint: 50,
      });
      expect(onSuccess).not.toHaveBeenCalled();
    },
  );

  it('关闭弹窗再重开同一会员时沿用原业务键，不同操作者或不同会员相互隔离，且不写持久存储', async () => {
    let expectedBizId = '';
    client.get.mockImplementation(async (url: string, config?: any) => {
      if (url === '/member/user/get') {
        return config?.params?.id === sampleMemberB.id
          ? sampleMemberB
          : sampleMemberA;
      }
      if (url === '/member/user/point-adjustment') {
        return {
          action: null,
          bizId: expectedBizId,
          createTime: null,
          point: null,
          recordId: null,
          settled: false,
          totalPoint: null,
          userId: null,
        };
      }
      throw new Error(`unexpected GET ${url}`);
    });
    client.put.mockRejectedValueOnce(new Error('network reset'));

    const forms = captureForms();
    const { modal, onSuccess, userStore } = await mountPointModal({
      operatorId: 'op-reopen-1',
    });

    // 1. 操作者 1 对会员 A 提交 50 积分遇断响应 -> 锁定原键
    modal.setData({ id: sampleMemberA.id }).open();
    await vi.dynamicImportSettled();
    await vi.waitFor(() => expect(forms.length).toBeGreaterThan(0), {
      timeout: WAIT_TIMEOUT,
    });
    await vi.waitFor(() => expect(modal.state.confirmDisabled).toBe(false), {
      timeout: WAIT_TIMEOUT,
    });
    await forms[0]!.setFieldValue('changePoint', 50);
    await nextTick();
    modal.onConfirm();
    await vi.waitFor(() => expect(client.put).toHaveBeenCalledTimes(1), {
      timeout: WAIT_TIMEOUT,
    });
    await vi.waitFor(() => expect(findButton('核对调账结果')).toBeTruthy(), {
      timeout: WAIT_TIMEOUT,
    });
    expectedBizId = (client.put.mock.calls[0]![1] as { bizId: string }).bizId;

    // 查账显示未落账时仍不得出现“重新填写”按钮
    findButton('核对调账结果')!.click();
    await vi.waitFor(
      () =>
        expect(document.body.textContent).toContain(
          '主库尚未查到该业务键落账记录',
        ),
      { timeout: WAIT_TIMEOUT },
    );
    expect(findButton('重新填写')).toBeUndefined();

    // 不落 localStorage / sessionStorage
    expect(localStorage.length).toBe(0);
    expect(sessionStorage.length).toBe(0);

    // 2. 关闭弹窗后打开会员 B -> 独立新键，不影响会员 A
    await modal.close();
    await nextTick();
    client.put.mockResolvedValueOnce(true);
    modal.setData({ id: sampleMemberB.id }).open();
    await vi.dynamicImportSettled();
    await vi.waitFor(() => expect(modal.state.confirmDisabled).toBe(false), {
      timeout: WAIT_TIMEOUT,
    });
    const formB = forms.at(-1)!;
    await formB.setFieldValue('changePoint', 15);
    await nextTick();
    modal.onConfirm();
    await vi.waitFor(() => expect(client.put).toHaveBeenCalledTimes(2), {
      timeout: WAIT_TIMEOUT,
    });
    const memberBBizId = (client.put.mock.calls[1]![1] as { bizId: string })
      .bizId;
    expect(memberBBizId).not.toBe(expectedBizId);
    expect(onSuccess).toHaveBeenCalledTimes(1);

    // 3. 切换为操作者 2 打开会员 A -> 与操作者 1 隔离，不使用操作者 1 的待核键
    userStore.setUserInfo(makeOperator('op-reopen-2'));
    client.put.mockResolvedValueOnce(true);
    modal.setData({ id: sampleMemberA.id }).open();
    await vi.dynamicImportSettled();
    await vi.waitFor(() => expect(modal.state.confirmDisabled).toBe(false), {
      timeout: WAIT_TIMEOUT,
    });
    expect(document.body.textContent).not.toContain(expectedBizId);
    const formOp2 = forms.at(-1)!;
    await formOp2.setFieldValue('changePoint', 25);
    await nextTick();
    modal.onConfirm();
    await vi.waitFor(() => expect(client.put).toHaveBeenCalledTimes(3), {
      timeout: WAIT_TIMEOUT,
    });
    const op2BizId = (client.put.mock.calls[2]![1] as { bizId: string }).bizId;
    expect(op2BizId).not.toBe(expectedBizId);
    expect(onSuccess).toHaveBeenCalledTimes(2);

    // 4. 切回操作者 1 重开会员 A -> 必须沿用原业务键和原金额，禁止改额，同额重试返回 true 后才释放键
    userStore.setUserInfo(makeOperator('op-reopen-1'));
    modal.setData({ id: sampleMemberA.id }).open();
    await vi.dynamicImportSettled();
    await vi.waitFor(() => expect(modal.state.confirmDisabled).toBe(false), {
      timeout: WAIT_TIMEOUT,
    });
    expect(document.body.textContent).toContain(`业务键：${expectedBizId}`);
    expect(findButton('重新填写')).toBeUndefined();

    const reopenedForm = forms.at(-1)!;
    await reopenedForm.setFieldValue('changePoint', 90);
    await nextTick();
    modal.onConfirm();
    await vi.dynamicImportSettled();
    await nextTick();
    expect(client.put).toHaveBeenCalledTimes(3);

    client.put.mockResolvedValueOnce(true);
    await reopenedForm.setFieldValue('changePoint', 50);
    await nextTick();
    modal.onConfirm();
    await vi.waitFor(() => expect(client.put).toHaveBeenCalledTimes(4), {
      timeout: WAIT_TIMEOUT,
    });
    expect(client.put.mock.calls[3]![1]).toEqual({
      bizId: expectedBizId,
      id: sampleMemberA.id,
      changePoint: 50,
    });
    expect(onSuccess).toHaveBeenCalledTimes(3);

    // 5. 拿到确定结果 true 后释放原键，再开同一会员应生成新业务键并允许填写新金额
    client.put.mockResolvedValueOnce(true);
    modal.setData({ id: sampleMemberA.id }).open();
    await vi.dynamicImportSettled();
    await vi.waitFor(() => expect(modal.state.confirmDisabled).toBe(false), {
      timeout: WAIT_TIMEOUT,
    });
    expect(document.body.textContent).not.toContain(expectedBizId);
    const nextForm = forms.at(-1)!;
    await nextForm.setFieldValue('changePoint', -10);
    await nextTick();
    modal.onConfirm();
    await vi.waitFor(() => expect(client.put).toHaveBeenCalledTimes(5), {
      timeout: WAIT_TIMEOUT,
    });
    const nextPayload = client.put.mock.calls[4]![1] as {
      bizId: string;
      changePoint: number;
      id: string;
    };
    expect(nextPayload.id).toBe(sampleMemberA.id);
    expect(nextPayload.changePoint).toBe(-10);
    expect(nextPayload.bizId).not.toBe(expectedBizId);
    expect(onSuccess).toHaveBeenCalledTimes(4);
  });

  it('首次提交收到明确业务拒绝后立即释放原键并允许换键重填', async () => {
    client.get.mockResolvedValue(sampleMemberA);
    client.put.mockRejectedValueOnce(
      new BusinessError(
        {
          code: 1_003_001_004,
          data: null,
          error: null,
          message: '会员积分余额不足',
        },
        { url: '/member/user/update-point' },
      ),
    );
    client.put.mockResolvedValueOnce(true);

    const forms = captureForms();
    const { modal, onSuccess } = await mountPointModal({
      operatorId: 'op-reject-release',
    });

    modal.setData({ id: sampleMemberA.id }).open();
    await vi.dynamicImportSettled();
    await vi.waitFor(() => expect(forms.length).toBeGreaterThan(0), {
      timeout: WAIT_TIMEOUT,
    });
    await vi.waitFor(() => expect(modal.state.confirmDisabled).toBe(false), {
      timeout: WAIT_TIMEOUT,
    });

    await forms[0]!.setFieldValue('changePoint', -999);
    await nextTick();
    modal.onConfirm();
    await vi.waitFor(() => expect(client.put).toHaveBeenCalledTimes(1), {
      timeout: WAIT_TIMEOUT,
    });
    await vi.waitFor(() => expect(modal.state.submitting).toBe(false), {
      timeout: WAIT_TIMEOUT,
    });
    const rejectedBizId = (client.put.mock.calls[0]![1] as { bizId: string })
      .bizId;
    expect(document.body.textContent).not.toContain('待确认调账');

    await forms[0]!.setFieldValue('changePoint', -20);
    await nextTick();
    modal.onConfirm();
    await vi.waitFor(() => expect(client.put).toHaveBeenCalledTimes(2), {
      timeout: WAIT_TIMEOUT,
    });
    const retryPayload = client.put.mock.calls[1]![1] as {
      bizId: string;
      changePoint: number;
      id: string;
    };
    expect(retryPayload.id).toBe(sampleMemberA.id);
    expect(retryPayload.changePoint).toBe(-20);
    expect(retryPayload.bizId).not.toBe(rejectedBizId);
    expect(onSuccess).toHaveBeenCalledTimes(1);
  });
});
