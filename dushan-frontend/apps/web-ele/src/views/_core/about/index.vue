<script lang="ts" setup>
import { Page } from '@vben/common-ui';
import {
  VBEN_DOC_URL,
  VBEN_GITHUB_URL,
  VBEN_PREVIEW_URL,
} from '@vben/constants';

import { $t } from '#/locales';

defineOptions({ name: 'About' });

// 共享 About 组件不接受明细标题，页面直接展示构建插件提供的元数据。
const metadata = __VBEN_ADMIN_METADATA__;
const fields = [
  ['page.about.version', metadata.version],
  ['page.about.license', metadata.license],
  ['page.about.built', metadata.buildTime],
] as const;
const links = [
  ['page.about.home', metadata.homepage],
  ['page.about.docs', VBEN_DOC_URL],
  ['page.about.preview', VBEN_PREVIEW_URL],
  ['page.about.github', VBEN_GITHUB_URL],
] as const;
const packages = [
  ['page.about.dependencies', metadata.dependencies],
  ['page.about.devDependencies', metadata.devDependencies],
] as const;
</script>

<template>
  <Page :title="$t('page.about.title')">
    <template #description>
      <p class="mt-3 text-sm/6">
        <a
          class="vben-link"
          :href="VBEN_GITHUB_URL"
          target="_blank"
          rel="noopener noreferrer"
        >
          Vben Admin
        </a>
        {{ $t('page.about.description') }}
      </p>
    </template>
    <section class="card-box p-5">
      <h2 class="text-lg">{{ $t('page.about.overview') }}</h2>
      <dl class="mt-4 grid grid-cols-2 text-sm/6 md:grid-cols-3 lg:grid-cols-4">
        <div v-for="[key, value] in fields" :key="key" class="border-t py-6">
          <dt class="font-medium">{{ $t(key) }}</dt>
          <dd class="mt-1 sm:mt-2">{{ value }}</dd>
        </div>
        <div v-for="[key, url] in links" :key="key" class="border-t py-6">
          <dt class="font-medium">{{ $t(key) }}</dt>
          <dd class="mt-1 sm:mt-2">
            <a
              :href="url"
              target="_blank"
              rel="noopener noreferrer"
              class="vben-link"
            >
              {{ $t('page.about.view') }}
            </a>
          </dd>
        </div>
        <div class="border-t py-6">
          <dt class="font-medium">{{ $t('page.about.author') }}</dt>
          <dd class="mt-1 sm:mt-2">
            <a
              :href="metadata.authorUrl"
              class="vben-link"
              target="_blank"
              rel="noopener noreferrer"
            >
              {{ metadata.authorName }}
            </a>
            <a
              v-if="metadata.authorEmail"
              class="vben-link"
              :href="`mailto:${metadata.authorEmail}`"
            >
              {{ metadata.authorEmail }}
            </a>
          </dd>
        </div>
      </dl>
    </section>
    <section
      v-for="[key, versions] in packages"
      :key="key"
      class="card-box mt-6 p-5"
    >
      <h2 class="text-lg">{{ $t(key) }}</h2>
      <dl class="mt-4 grid grid-cols-2 text-sm md:grid-cols-3 lg:grid-cols-4">
        <div
          v-for="(version, name) in versions"
          :key="name"
          class="border-t py-3"
        >
          <dt>{{ name }}</dt>
          <dd class="mt-1 text-foreground/80">{{ version }}</dd>
        </div>
      </dl>
    </section>
  </Page>
</template>
