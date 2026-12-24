import { afterEach, describe, expect, it, vi } from 'vitest';

import { useDetailSchema, useFormSchema } from '#/views/member/user/data';

import { setCurrentTimezone } from '../../dushan-frontend/packages/@core/base/shared/src/utils/date';

vi.mock('#/services/session/runtime', () => import('./session-fixture'));
vi.mock('#/services/dictionary/context', () => ({
  useDictionary: () => ({
    getDictData: () => undefined,
    getDictLabel: () => '',
    getDictOptions: () => [],
  }),
}));

vi.mock('#/api/member/group', () => ({
  getSimpleMemberGroupList: vi.fn(async () => []),
}));
vi.mock('#/api/member/level', () => ({
  getSimpleMemberLevelList: vi.fn(async () => []),
}));
vi.mock('#/api/member/tag', () => ({
  getSimpleMemberTagList: vi.fn(async () => []),
}));

afterEach(() => {
  setCurrentTimezone();
});

describe('会员生日按日历日期处理，负时区不偏移', () => {
  it('表单生日日期选择器使用纯日期 YYYY-MM-DD 格式而非带时间 ISO 串', () => {
    const schema = useFormSchema();
    const birthdayField = schema.find((item) => item.fieldName === 'birthday');
    expect(birthdayField).toBeDefined();
    const props = birthdayField!.componentProps as Record<string, unknown>;
    expect(props.valueFormat).toBe('YYYY-MM-DD');
  });

  it('详情页在负时区展示后端返回 ISO 零点生日时保持原日期不前移一天', () => {
    setCurrentTimezone('America/Los_Angeles');
    const detailSchema = useDetailSchema();
    const birthdayItem = detailSchema.find((item) => item.field === 'birthday');
    expect(birthdayItem).toBeDefined();
    expect(typeof birthdayItem!.content).toBe('function');

    const content = birthdayItem!.content as (data: Record<string, any>) => unknown;
    expect(content({ birthday: '1995-06-15T00:00:00' })).toBe('1995-06-15');
    expect(content({ birthday: '1995-06-15' })).toBe('1995-06-15');
    expect(content({ birthday: null })).toBe('-');
  });
});
