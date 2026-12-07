import type { OjCaseList, OjCaseRow, OjFailure } from '../../../types';
import type { DrawerTab } from './diagnosis';

/** 点某个门禁/阶段时携带的范围：决定跳到哪一条失败。 */
export interface InspectScope {
  tab: DrawerTab;
  track?: string;
  kind?: 'rule' | 'judge';
}

/** 按范围挑出第一条可以下钻的失败；没有则返回 null，由调用方给出具体文案。 */
export function pickFailure(failures: OjFailure[], scope: InspectScope): OjFailure | null {
  const match = failures.find((failure) => {
    if (scope.track && failure.track !== scope.track) return false;
    if (scope.kind === 'rule') return (failure.failed_checks ?? []).length > 0;
    if (scope.kind === 'judge') return (failure.judge_dims ?? []).length > 0;
    return true;
  });
  return match ?? null;
}

/** 失败列表按赛道计数：表格里每行用它标「本赛道失败了几条」。 */
export function failuresByTrack(failures: OjFailure[]): Record<string, number> {
  const counts: Record<string, number> = {};
  for (const failure of failures) {
    const key = failure.track || '?';
    counts[key] = (counts[key] ?? 0) + 1;
  }
  return counts;
}

type CasesFetcher = (options: {
  track?: string;
  limit: number;
  offset: number;
}) => Promise<OjCaseList>;

const PAGE = 200;
const MAX_PAGES = 25;

/** 在批次里按 case_id 找一行，找不到返回 undefined。 */
export async function findCaseRow(
  caseId: string,
  fetchCases: CasesFetcher,
  track?: string,
): Promise<OjCaseRow | undefined> {
  let offset = 0;
  for (let page = 0; page < MAX_PAGES; page += 1) {
    const chunk = await fetchCases({ track, limit: PAGE, offset });
    const hit = chunk.items.find((item) => item.case_id === caseId);
    if (hit) return hit;
    offset += chunk.items.length;
    if (chunk.items.length === 0 || offset >= chunk.total) return undefined;
  }
  return undefined;
}
