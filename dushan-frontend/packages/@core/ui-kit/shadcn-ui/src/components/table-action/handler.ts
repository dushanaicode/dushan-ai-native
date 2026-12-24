import type { ActionItem } from './types';

function formatActionLabel(action: ActionItem): string {
  if (typeof action.text === 'string' && action.text.trim().length > 0) {
    return action.text.trim();
  }
  if (action.key !== undefined) {
    return String(action.key);
  }
  return '未命名操作';
}

/** 校验并解析表格操作项的处理函数，缺失处理器时立即报错。 */
export function resolveActionHandler(action: ActionItem): () => void {
  const label = formatActionLabel(action);
  if (action.popConfirm) {
    if (typeof action.popConfirm.confirm === 'function') {
      return action.popConfirm.confirm;
    }
    if (typeof action.onClick === 'function') {
      return action.onClick;
    }
    throw new Error(`表格确认操作“${label}”缺少 confirm 或 onClick 处理函数`);
  }
  if (typeof action.onClick === 'function') {
    return action.onClick;
  }
  throw new Error(`表格操作“${label}”缺少 onClick 处理函数`);
}
