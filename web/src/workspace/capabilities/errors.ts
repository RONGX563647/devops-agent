/** 能力域错误翻译：后端给 `{code, message}`，这里翻成「用户下一步该做什么」。
 *
 * 只做映射，不判断错误类型以外的业务：调用方统一 `reasonOf(err)`。
 */

import { ApiError } from '../../api/http';

const CODE_HINT: Record<string, string> = {
  capability_probe_failed: '探测失败：命令跑不起来，检查 command / args',
  capability_probe_timeout: '探测超时：启动太慢或卡住了',
  capability_transport_unsupported: '本机 stdio 未开启，换个执行位置或开启本机执行',
  capability_placement_unavailable: '这个位置没有可用的执行面（沙箱未就绪）',
  capability_name_conflict: '名字已被占用，换一个',
  capability_limit_exceeded: '数量到上限了，先删掉不用的',
  capability_skill_invalid: '技能包不合法（缺 SKILL.md 或超出大小）',
  capability_link_invalid: '链接不合法，或链接导入未开启',
  capability_link_blocked: '链接指向的地址不被允许',
  capability_link_failed: '下载失败，稍后重试',
  capability_secret_missing: '缺少密钥引用',
  capability_binding_conflict: '还在启用，先停用再删除',
  capability_invalid: '参数不合法',
};

/** 结构化 detail（`{code,message}`）翻成人话；没有命中码时回落后端 message。 */
function describe(detail: { code?: string; message?: string } | null, status: number): string {
  const hint = CODE_HINT[detail?.code ?? ''];
  if (hint) return detail?.message ? `${hint}：${detail.message}` : hint;
  return detail?.message ?? `请求失败 ${status}`;
}

/** 把 ApiError 的 detail（字符串或 `{code,message}`）翻成一句人话。 */
export function reasonOf(err: unknown): string {
  if (!(err instanceof ApiError)) {
    return err instanceof Error ? err.message : '请求失败';
  }
  if (typeof err.detail === 'string') return err.detail;
  return describe(err.detail as { code?: string; message?: string } | null, err.status);
}
