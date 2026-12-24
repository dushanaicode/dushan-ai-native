import { createApp, h, nextTick } from 'vue';

import { afterAll, beforeEach, expect, it, onTestFinished, vi } from 'vitest';

import { setupI18n } from '../../dushan-frontend/apps/web-ele/src/locales';
import ImportForm from '../../dushan-frontend/apps/web-ele/src/views/system/user/modules/import-form.vue';
import { useVbenModal } from '../../dushan-frontend/packages/effects/common-ui/src';

import { signedInSession } from './session-fixture';

vi.mock('#/services/session/runtime', () => import('./session-fixture'));

const { errorMessage, upload } = vi.hoisted(() => ({
  errorMessage: vi.fn(),
  upload: vi.fn(),
}));

vi.mock('#/api/request', () => ({
  requestClient: { download: vi.fn(), upload },
}));
vi.mock('element-plus', async (importOriginal) => {
  const actual = await importOriginal<typeof import('element-plus')>();
  return {
    ...actual,
    ElMessage: {
      ...actual.ElMessage,
      error: errorMessage,
      success: vi.fn(),
      warning: vi.fn(),
    },
  };
});

beforeEach(() => {
  vi.clearAllMocks();
  upload.mockResolvedValue({
    createUsernames: ['alice'],
    failureUsernames: {},
    updateUsernames: [],
  });
});

afterAll(() => vi.dynamicImportSettled());

async function mountImportModal() {
  const [Modal, modal] = useVbenModal({ connectedComponent: ImportForm });
  const app = createApp({ render: () => h(Modal) });
  await setupI18n(app);
  const host = document.createElement('div');
  document.body.append(host);
  app.mount(host);
  onTestFinished(() => {
    app.unmount();
    host.remove();
  });
  modal.open();
  await vi.dynamicImportSettled();
  await nextTick();
  return { modal };
}

function selectFile(file: File) {
  const input = document.querySelector<HTMLInputElement>('input[type="file"]');
  expect(input).not.toBeNull();
  Object.defineProperty(input!, 'files', {
    configurable: true,
    value: [file],
  });
  input!.dispatchEvent(new Event('change', { bubbles: true }));
}

it('用户导入弹窗只允许 .xlsx，拒绝 .xls 文件并放行 .xlsx 文件', async () => {
  const { modal } = await mountImportModal();

  const fileInput = document.querySelector<HTMLInputElement>(
    'input[type="file"]',
  );
  expect(fileInput?.getAttribute('accept')).toBe('.xlsx');
  expect(document.body.textContent).not.toContain('xls、');

  const xlsFile = new File(['legacy'], 'users.xls', {
    type: 'application/vnd.ms-excel',
  });
  selectFile(xlsFile);
  await nextTick();

  expect(errorMessage).toHaveBeenCalledWith('只允许上传 xlsx 文件');
  modal.onConfirm();
  await nextTick();
  expect(upload).not.toHaveBeenCalled();

  const xlsxFile = new File(['xlsx-bytes'], 'users.xlsx', {
    type: 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',
  });
  selectFile(xlsxFile);
  await nextTick();

  modal.onConfirm();
  await vi.waitFor(() =>
    expect(upload).toHaveBeenCalledExactlyOnceWith(
      '/system/user/import',
      expect.objectContaining({ file: xlsxFile, updateSupport: 'false' }),
      { __session: signedInSession },
    ),
  );
});
