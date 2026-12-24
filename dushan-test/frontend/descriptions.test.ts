import { createApp, h } from 'vue';

import { afterEach, describe, expect, it } from 'vitest';

import { useDescription } from '../../dushan-frontend/apps/web-ele/src/components/description/use-description';
import VbenDescriptions from '../../dushan-frontend/packages/@core/ui-kit/shadcn-ui/src/components/descriptions/descriptions.vue';

const disposers: Array<() => void> = [];

afterEach(() => {
  for (const dispose of disposers.splice(0)) dispose();
});

function mount(render: () => ReturnType<typeof h>) {
  const container = document.createElement('div');
  document.body.append(container);
  const app = createApp({ render });
  const errors: unknown[] = [];
  app.config.errorHandler = (error) => errors.push(error);
  app.mount(container);
  disposers.push(() => {
    app.unmount();
    container.remove();
  });
  return { container, errors };
}

describe('VbenDescriptions 描述列表布局与换行', () => {
  it('给定标签宽度时启用固定表布局与 colgroup，长值单元格自动换行且外层不叠 w-full', () => {
    const longBizId = 'admin:10100000010001:8e304bb182534889aed2f7b0ea418f79';
    const { container, errors } = mount(() =>
      h(VbenDescriptions, {
        bordered: true,
        class: 'mx-4',
        column: 2,
        items: [
          { content: '管理员修改', key: 'title', label: '积分标题', span: 2 },
          { content: '786416095166500864', key: 'id', label: '记录编号' },
          { content: longBizId, key: 'bizId', label: '业务编码' },
        ],
        labelStyle: { width: '120px' },
        layout: 'horizontal',
        size: 'small',
      }),
    );

    expect(errors).toEqual([]);

    const wrapper = container.firstElementChild as HTMLElement;
    expect(wrapper.classList.contains('mx-4')).toBe(true);
    expect(wrapper.classList.contains('w-full')).toBe(false);

    const table = wrapper.querySelector('table')!;
    expect(table.classList.contains('table-fixed')).toBe(true);
    expect(table.classList.contains('w-full')).toBe(true);

    // 即使首行存在 span: 2，colgroup 仍为两对 label/content 列锁死标签列宽 120px
    const cols = [...table.querySelectorAll('colgroup col')] as HTMLElement[];
    expect(cols).toHaveLength(4);
    expect(cols[0]!.style.width).toBe('120px');
    expect(cols[1]!.style.width).toBe('');
    expect(cols[2]!.style.width).toBe('120px');
    expect(cols[3]!.style.width).toBe('');

    const ths = [...table.querySelectorAll('th')] as HTMLElement[];
    expect(ths).toHaveLength(3);
    for (const th of ths) {
      expect(th.style.width).toBe('120px');
      expect(th.classList.contains('whitespace-nowrap')).toBe(false);
    }

    const bizIdCell = [...table.querySelectorAll('td')].find(
      (td) => td.textContent?.trim() === longBizId,
    ) as HTMLElement | undefined;
    expect(bizIdCell).toBeTruthy();
    expect(bizIdCell!.classList.contains('wrap-anywhere')).toBe(true);
  });

  it('未给定标签宽度时保持自动表布局，标签不竖排且长值单元格自动换行', () => {
    const longUa =
      'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36/superlongunbreakabletokenwithoutspaces';
    const [Descriptions] = useDescription({
      componentProps: {
        bordered: true,
        column: 1,
      },
      data: {
        id: '1001',
        userAgent: longUa,
      },
      schema: [
        { field: 'id', label: '日志编号' },
        { field: 'userAgent', label: '浏览器' },
      ],
    });

    const { container, errors } = mount(() => h(Descriptions));
    expect(errors).toEqual([]);

    const table = container.querySelector('table')!;
    expect(table.classList.contains('table-auto')).toBe(true);
    expect(table.querySelector('colgroup')).toBeNull();

    const ths = [...table.querySelectorAll('th')] as HTMLElement[];
    expect(ths).toHaveLength(2);
    for (const th of ths) {
      expect(th.classList.contains('whitespace-nowrap')).toBe(true);
    }

    const tds = [...table.querySelectorAll('td')] as HTMLElement[];
    expect(tds).toHaveLength(2);
    for (const td of tds) {
      expect(td.classList.contains('wrap-anywhere')).toBe(true);
    }
  });

  it('非边框模式下保留原有排版并支持内容长值自动换行', () => {
    const longToken = 'token_'.repeat(20);
    const { container, errors } = mount(() =>
      h(VbenDescriptions, {
        bordered: false,
        column: 2,
        items: [
          { content: '短值', key: 'short', label: '名称' },
          { content: longToken, key: 'long', label: '令牌' },
        ],
        labelStyle: { width: '100px' },
      }),
    );

    expect(errors).toEqual([]);
    const table = container.querySelector('table')!;
    expect(table.classList.contains('table-auto')).toBe(true);

    const contentSpans = [
      ...table.querySelectorAll('td > div > span:last-child'),
    ];
    expect(contentSpans).toHaveLength(2);
    for (const span of contentSpans) {
      expect(span.classList.contains('min-w-0')).toBe(true);
      expect(span.classList.contains('wrap-anywhere')).toBe(true);
    }
  });

  it('边框模式样式挂到单元格本体不重复挂在内层 span，垂直布局同样支持长值换行', () => {
    const { container, errors } = mount(() =>
      h(VbenDescriptions, {
        bordered: true,
        column: 2,
        items: [
          {
            content: '值 A',
            contentStyle: { color: 'rgb(1, 2, 3)' },
            key: 'a',
            label: '项 A',
            labelStyle: { textAlign: 'right' },
          },
          { content: '值 B', key: 'b', label: '项 B' },
        ],
        labelStyle: { width: 140 },
      }),
    );

    expect(errors).toEqual([]);
    const cols = [
      ...container.querySelectorAll('colgroup col'),
    ] as HTMLElement[];
    expect(cols[0]!.style.width).toBe('140px');
    expect(cols[2]!.style.width).toBe('140px');

    const firstTh = container.querySelector('th') as HTMLElement;
    expect(firstTh.style.textAlign).toBe('right');
    expect(firstTh.querySelector('span')?.getAttribute('style')).toBeNull();

    const firstTd = container.querySelector('td') as HTMLElement;
    expect(firstTd.style.color).toBe('rgb(1, 2, 3)');
    expect(firstTd.querySelector('span')?.getAttribute('style')).toBeNull();

    const vertical = mount(() =>
      h(VbenDescriptions, {
        bordered: true,
        column: 2,
        items: [
          { content: 'x'.repeat(80), key: 'v1', label: '垂直标签' },
          { content: '短值', key: 'v2', label: '另一列' },
        ],
        layout: 'vertical',
      }),
    );
    expect(vertical.errors).toEqual([]);
    const vTable = vertical.container.querySelector('table')!;
    expect(vTable.classList.contains('table-auto')).toBe(true);
    expect(vTable.querySelector('colgroup')).toBeNull();
    const vTh = vTable.querySelector('th')!;
    expect(vTh.classList.contains('whitespace-nowrap')).toBe(false);
    const vTd = vTable.querySelector('td')!;
    expect(vTd.classList.contains('wrap-anywhere')).toBe(true);
  });
});
