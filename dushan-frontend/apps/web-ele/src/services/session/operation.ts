import { onScopeDispose } from 'vue';

import { getSession } from './runtime';

/** 页面或编辑器持有所属会话，异步回调不能改用后来登录的身份。 */
export function useSessionOperation() {
  const session = getSession();
  const snapshot = session.capture();
  let active = true;
  let revision = 0;

  onScopeDispose(() => {
    active = false;
  });

  function isCurrent() {
    return (
      active &&
      snapshot.token !== null &&
      session.capture().generation === snapshot.generation
    );
  }

  return {
    config: { __session: snapshot },
    isCurrent,
    // 弹窗重新打开或关闭后，旧的加载和校验结果不能用于另一个编辑目标。
    changeTarget() {
      revision += 1;
    },
    bindTarget() {
      const expected = revision;
      return () => revision === expected && isCurrent();
    },
  };
}
