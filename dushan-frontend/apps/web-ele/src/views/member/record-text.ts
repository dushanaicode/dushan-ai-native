import { $t } from '#/locales';
import { member } from '#/locales/langs/zh-CN/page.json';

// The server stores the original Chinese templates alongside custom text.
// Only translate a record when both its business code and stored text match.
type History = 'experienceRecord' | 'pointRecord';

export function recordTitle(history: History, code: number, title: string) {
  const titles: Record<number, string> = member[history].titles;
  return titles[code] === title
    ? $t(`page.member.${history}.titles.${code}`)
    : title;
}

export function recordDescription(
  history: History,
  code: number,
  amount: number,
  description: null | string,
) {
  if (description === null) return '-';
  const templates: Record<number, string> = member[history].descriptions;
  const template = templates[code];
  return template && template.replace('{0}', String(amount)) === description
    ? $t(`page.member.${history}.descriptions.${code}`, [amount])
    : description;
}

export function levelDescription(description: string) {
  for (const [key, template] of Object.entries(member.levelRecord.changes)) {
    const [prefix] = template.split('{0}');
    if (template === description)
      return $t(`page.member.levelRecord.changes.${key}`);
    if (prefix && prefix !== template && description.startsWith(prefix)) {
      return $t(`page.member.levelRecord.changes.${key}`, [
        description.slice(prefix.length),
      ]);
    }
  }
  return description;
}
