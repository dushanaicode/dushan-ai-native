import { defineOverridesPreferences } from '@vben/preferences';

import { projectLinks } from '#/services/doc-links';

export const applicationAccessMode = 'mixed';
export const applicationEnableRefreshToken = true;

/**
 * @description 项目配置文件
 * 只需要覆盖项目中的一部分配置，不需要的配置不用覆盖，会自动使用默认配置
 * 初始化时应用指定的首页优先于本地缓存，升级后无需清空偏好。
 */
export const overridesPreferences = defineOverridesPreferences({
  // overrides
  app: {
    // 首页、个人中心和站内信是本地路由，需与后端授权菜单合并。
    accessMode: applicationAccessMode,
    defaultAvatar: `${import.meta.env.BASE_URL}default-avatar.svg`,
    defaultHomePath: '/home',
    enableRefreshToken: applicationEnableRefreshToken,
    name: import.meta.env.VITE_APP_TITLE,
  },
  copyright: {
    companyName: 'dushan-ai-native',
    companySiteLink: projectLinks.github,
    date: '2026',
    enable: true,
    icp: '',
    icpLink: '',
  },
  // 暂无品牌 Logo 图片，只显示应用名文字
  logo: {
    source: '',
    sourceDark: '',
  },
});
