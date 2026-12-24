import { createApp, h, nextTick } from 'vue';

import { addIcon } from '../../dushan-frontend/packages/icons/src';

import {
  afterAll,
  beforeAll,
  describe,
  expect,
  it,
  onTestFinished,
  vi,
} from 'vitest';

import { initComponentAdapter } from '../../dushan-frontend/apps/web-ele/src/adapter/component';
import {
  initSetupVbenForm,
  useVbenForm,
  z,
} from '../../dushan-frontend/apps/web-ele/src/adapter/form';
import { setupI18n } from '../../dushan-frontend/apps/web-ele/src/locales';

beforeAll(() => {
  addIcon('lucide:folder', {
    body: '<path d="M0 0h24v24H0z"/>',
    height: 24,
    width: 24,
  });
  addIcon('lucide:home', {
    body: '<path d="M0 0h24v24H0z"/>',
    height: 24,
    width: 24,
  });
});

afterAll(() => vi.dynamicImportSettled(), 60_000);

async function mountIconPickerForm(icons: string[]) {
  await initComponentAdapter();
  await initSetupVbenForm();

  let api!: ReturnType<typeof useVbenForm>[1];
  const app = createApp({
    setup() {
      const [Form, formApi] = useVbenForm({
        schema: [
          {
            component: 'IconPicker',
            componentProps: {
              autoFetchApi: false,
              icons,
              prefix: '',
            },
            fieldName: 'icon',
            label: '菜单图标',
            rules: z.string().min(1, '请选择菜单图标'),
          },
        ],
        showDefaultActions: false,
      });
      api = formApi;
      return () => h(Form);
    },
  });

  await setupI18n(app);
  const host = document.createElement('div');
  document.body.append(host);
  app.mount(host);
  onTestFinished(() => {
    app.unmount();
    host.remove();
  });

  await vi.dynamicImportSettled();
  const input = await vi.waitFor(() => {
    const element = host.querySelector<HTMLInputElement>('input');
    expect(element).not.toBeNull();
    return element!;
  });

  return { api, host, input };
}

describe('IconPicker 表单适配回写', () => {
  it('手动输入图标名能写回表单值并通过必填校验', async () => {
    const { api, input } = await mountIconPickerForm(['lucide:folder']);

    input.value = 'lucide:folder';
    input.dispatchEvent(new Event('input', { bubbles: true }));
    await nextTick();

    await vi.waitFor(async () => {
      expect(await api.getValues()).toMatchObject({ icon: 'lucide:folder' });
    });
    await expect(api.validate()).resolves.toMatchObject({ valid: true });
  });

  it('在图标选择弹窗中点击图标能写回表单值并通过必填校验', async () => {
    const { api, input } = await mountIconPickerForm(['lucide:home']);

    input.click();
    await nextTick();

    const optionButton = await vi.waitFor(() => {
      const button = document.body.querySelector<HTMLButtonElement>(
        '.grid-cols-6 button',
      );
      expect(button).not.toBeNull();
      return button!;
    });

    optionButton.click();
    await nextTick();

    await vi.waitFor(async () => {
      expect(await api.getValues()).toMatchObject({ icon: 'lucide:home' });
    });
    await expect(api.validate()).resolves.toMatchObject({ valid: true });
  });
});
