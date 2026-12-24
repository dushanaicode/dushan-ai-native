<script lang="ts" setup>
import type { VxeTableGridOptions } from '#/adapter/vxe-table';
import type { MemberSignInRecordApi } from '#/api/member/sign-in-record';

import { Page } from '@vben/common-ui';

import { useVbenVxeGrid } from '#/adapter/vxe-table';
import { getMemberSignInRecordPage } from '#/api/member/sign-in-record';
import { $t } from '#/locales';

import { useGridColumns, useGridFormSchema } from './data';

defineOptions({ name: 'MemberSignInRecord' });

const [Grid] = useVbenVxeGrid<MemberSignInRecordApi.SignInRecordRespVO>({
  formOptions: {
    schema: useGridFormSchema(),
  },
  gridOptions: {
    columns: useGridColumns(),
    height: 'auto',
    keepSource: true,
    proxyConfig: {
      ajax: {
        query: (
          { page }: { page: { currentPage: number; pageSize: number } },
          formValues: MemberSignInRecordApi.SignInRecordPageReqVO,
        ) =>
          getMemberSignInRecordPage({
            ...formValues,
            page: page.currentPage,
            pageSize: page.pageSize,
          }),
      },
    },
    rowConfig: { keyField: 'id' },
    toolbarConfig: { refresh: true, search: true },
  } as VxeTableGridOptions<MemberSignInRecordApi.SignInRecordRespVO>,
});
</script>

<template>
  <Page auto-content-height>
    <Grid :table-title="$t('page.member.signIn.listTitle')" />
  </Page>
</template>
