export function controls(page, assert) {
  const main = () => page.locator('#__vben_main_content');
  const dialog = () => page.getByRole('dialog').last();
  const exact = (text) =>
    new RegExp(`${text.replaceAll(/[.*+?^${}()|[\]\\]/g, String.raw`\$&`)}$`);
  async function responseDuring(path, method, operation) {
    const [response] = await Promise.all([
      page.waitForResponse(
        async (response) => {
          if (
            new URL(response.url()).pathname !== path ||
            response.request().method() !== method
          )
            return false;
          if (response.status() !== 200) return true;
          const contentType = response.headers()['content-type'];
          if (
            typeof contentType !== 'string' ||
            !contentType.toLowerCase().includes('application/json')
          )
            return true;
          const raw = await response.text();
          if (raw.trim().length === 0) return true;
          const body = JSON.parse(raw);
          const idempotent =
            method === 'GET' || method === 'HEAD' || method === 'OPTIONS';
          return (
            body.code !== 1_004_003 &&
            !(idempotent && body.code === 1_004_004)
          );
        },
        { timeout: 15_000 },
      ),
      operation(),
    ]);
    assert.equal(response.status(), 200, '接口 HTTP 状态不符');
    const contentType = response.headers()['content-type'];
    assert.ok(
      typeof contentType === 'string' &&
        contentType.toLowerCase().includes('application/json'),
      '接口未返回 JSON',
    );
    const raw = await response.text();
    assert.ok(raw.trim().length > 0, '接口返回空响应体');
    const body = JSON.parse(raw);
    assert.ok(body.code === 0, '接口业务失败');
    return body.data;
  }
  async function waitFullscreenLoadingHidden(timeout = 10_000) {
    await page.waitForFunction(
      () => {
        const masks = [
          ...document.querySelectorAll('.el-loading-mask.is-fullscreen'),
        ];
        return masks.every((mask) => {
          const style = getComputedStyle(mask);
          return (
            style.display === 'none' ||
            style.visibility === 'hidden' ||
            mask.getClientRects().length === 0
          );
        });
      },
      null,
      { timeout },
    );
  }
  return {
    main,
    dialog,
    responseDuring,
    waitFullscreenLoadingHidden,
    async fill(label, value, scope = dialog()) {
      await scope.getByLabel(exact(label)).fill(String(value));
      await scope.getByLabel(exact(label)).press('Tab');
    },
    async select(label, option, scope = dialog()) {
      await scope.getByRole('combobox', { name: exact(label) }).press('Enter');
      await page.getByRole('option', { name: option, exact: true }).click();
    },
    async toggle(label, checked, scope = dialog()) {
      const input = scope.getByRole('switch', { name: exact(label) });
      if ((await input.isChecked()) !== checked)
        await input.locator('..').click();
    },
    async create(button, endpoint, fill) {
      await main().getByRole('button', { name: button, exact: true }).click();
      await dialog().waitFor();
      await fill();
      const id = await responseDuring(`${endpoint}/create`, 'POST', () =>
        dialog()
          .getByRole('button', { name: /^(确认|保存)$/ })
          .last()
          .click(),
      );
      await dialog().waitFor({ state: 'hidden' });
      return id;
    },
    rows(id) {
      return main().locator(`tr[rowid="${id}"]`);
    },
    async rowButton(id, name) {
      await main()
        .locator(`tr[rowid="${id}"]`)
        .getByRole('button', { name, exact: true })
        .last()
        .click();
    },
    async close() {
      const activeDialog = dialog();
      await activeDialog.locator(':scope > button:has(svg.lucide-x)').click();
      await activeDialog.waitFor({ state: 'hidden' });
    },
    async search(label, value) {
      await main()
        .getByRole('textbox', { name: exact(label) })
        .fill(value);
      await main().getByRole('button', { name: '搜索', exact: true }).click();
    },
    async waitSwitchReady(control, timeout = 10_000) {
      const deadline = Date.now() + timeout;
      await waitFullscreenLoadingHidden(timeout);
      await control.waitFor({
        state: 'visible',
        timeout: Math.max(1, deadline - Date.now()),
      });
      while (true) {
        const remaining = deadline - Date.now();
        if (remaining <= 0) {
          throw new Error(
            `开关控件在 ${timeout}ms 内仍处于加载或禁用状态，无法点击`,
          );
        }
        await waitFullscreenLoadingHidden(remaining);
        const ready = await control.evaluate(
          (element) => {
            if (element.classList.contains('is-disabled')) return false;
            if (element.querySelector('.is-loading') !== null) return false;
            const input = element.querySelector('input');
            if (input !== null && input.disabled) return false;
            return true;
          },
          undefined,
          { timeout: Math.max(1, deadline - Date.now()) },
        );
        if (ready) return;
        await page.waitForTimeout(
          Math.min(100, Math.max(1, deadline - Date.now())),
        );
      }
    },
    async confirm(options = {}) {
      const button =
        options.button === undefined ? /^(确定|确认)$/ : options.button;
      const exactButton =
        options.exact === undefined
          ? typeof button === 'string'
          : options.exact === true;
      const timeout = options.timeout === undefined ? 8000 : options.timeout;
      const boxes = page.locator(
        '[role="alertdialog"]:visible, .el-message-box:visible',
      );
      try {
        await boxes.first().waitFor({ state: 'visible', timeout });
      } catch {
        throw new Error(
          `期待出现可见的确认框（[role="alertdialog"] 或 .el-message-box），但在 ${timeout}ms 内未弹出`,
          { cause: 'confirmation-missing' },
        );
      }
      const countBefore = await boxes.count();
      const activeBox = boxes.nth(countBefore - 1);
      const confirmButton = activeBox.getByRole('button', {
        name: button,
        exact: exactButton,
      });
      try {
        await confirmButton.waitFor({ state: 'visible', timeout });
      } catch {
        throw new Error(
          `确认框内未出现匹配的确认按钮（${String(button)}）`,
        );
      }
      await confirmButton.click({ timeout });
      try {
        await boxes.nth(countBefore - 1).waitFor({ state: 'hidden', timeout });
      } catch {
        throw new Error(
          `点击确认按钮后，确认框在 ${timeout}ms 内未关闭`,
        );
      }
    },
    async popconfirm(options = {}) {
      const button = options.button === undefined ? '确定' : options.button;
      const exactButton =
        options.exact === undefined
          ? typeof button === 'string'
          : options.exact === true;
      const timeout = options.timeout === undefined ? 8000 : options.timeout;
      const popups = page.locator('.el-popconfirm:visible');
      try {
        await popups.first().waitFor({ state: 'visible', timeout });
      } catch {
        throw new Error(
          `期待出现可见的气泡确认框（.el-popconfirm），但在 ${timeout}ms 内未弹出`,
        );
      }
      const countBefore = await popups.count();
      const activePopup = popups.nth(countBefore - 1);
      const actionButton = activePopup.getByRole('button', {
        name: button,
        exact: exactButton,
      });
      try {
        await actionButton.waitFor({ state: 'visible', timeout });
      } catch {
        throw new Error(
          `气泡确认框内未出现匹配的按钮（${String(button)}）`,
        );
      }
      await actionButton.click({ timeout });
      try {
        await popups.nth(countBefore - 1).waitFor({ state: 'hidden', timeout });
      } catch {
        throw new Error(
          `点击气泡确认框按钮后，确认框在 ${timeout}ms 内未关闭`,
        );
      }
    },
  };
}
