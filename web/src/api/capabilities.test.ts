import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import {
  createCapability,
  deleteCapability,
  disableCapability,
  enableCapability,
  fetchCapabilities,
  fetchCapability,
  fetchCapabilityAudit,
  fetchEffectiveCapabilities,
  importSkill,
  probeCapability,
  setCapabilityBinding,
  updateCapability,
} from './capabilities';
import { ApiError } from './http';
import type { CapabilityDetail, CapabilityDraft, CapabilityItem } from '../types/capability';

const fetchMock = vi.fn();

/** 只实现被测代码用到的 ok / status / json，避免依赖真实 Response。 */
function reply(body: unknown, status = 200): Promise<Response> {
  return Promise.resolve({
    ok: status >= 200 && status < 300,
    status,
    json: async () => body,
  } as Response);
}

function capability(over: Partial<CapabilityItem> = {}): CapabilityItem {
  return {
    id: 'cap_1',
    kind: 'mcp',
    name: 'github-mcp',
    description: '',
    transport: 'stdio',
    placement: 'local',
    enabled: false,
    health: 'unknown',
    last_error: '',
    last_probe_at: null,
    created_at: '2026-11-29T10:00:00',
    updated_at: '2026-11-29T10:00:00',
    tool_count: 0,
    write_tool_count: 0,
    tools: [],
    bindings: [],
    spec: {},
    effective: false,
    ...over,
  };
}

const DRAFT: CapabilityDraft = {
  name: 'github-mcp',
  description: '只读查询',
  transport: 'stdio',
  placement: 'opensandbox',
  command: 'npx',
  args: ['-y', '@modelcontextprotocol/server-github'],
  env: { GITHUB_TOKEN: 'vault://github-token' },
};

beforeEach(() => {
  fetchMock.mockReset();
  vi.stubGlobal('fetch', fetchMock);
});

afterEach(() => {
  vi.unstubAllGlobals();
});

describe('列表与详情', () => {
  it('把 kind / q / session_id 拼进查询串', async () => {
    fetchMock.mockReturnValueOnce(reply({ items: [] }));
    await fetchCapabilities('mcp', 'git', 'sess-1');
    expect(fetchMock).toHaveBeenCalledWith(
      '/api/capabilities?kind=mcp&q=git&session_id=sess-1',
    );
  });

  it('无参数时不带问号', async () => {
    fetchMock.mockReturnValueOnce(reply({ items: [] }));
    await fetchCapabilities();
    expect(fetchMock).toHaveBeenCalledWith('/api/capabilities');
  });

  it('详情走 /{id} 并对 id 做编码', async () => {
    fetchMock.mockReturnValueOnce(reply({ ...capability(), audit: [] }));
    const result = await fetchCapability('a/b');
    expect(fetchMock).toHaveBeenCalledWith('/api/capabilities/a%2Fb');
    expect(result.id).toBe('cap_1');
  });

  it('审计返回 items 数组本身', async () => {
    const entry = { id: 1, action: 'enable', actor: 'local', detail: {}, at: 'now' };
    fetchMock.mockReturnValueOnce(reply({ items: [entry] }));
    const result = await fetchCapabilityAudit('cap_1', 5);
    expect(fetchMock).toHaveBeenCalledWith('/api/capabilities/cap_1/audit?limit=5');
    expect(result).toEqual([entry]);
  });
});

describe('写操作', () => {
  it('新增发 POST JSON', async () => {
    fetchMock.mockReturnValueOnce(reply(capability(), 201));
    await createCapability(DRAFT);
    expect(fetchMock).toHaveBeenCalledWith('/api/capabilities', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(DRAFT),
    });
  });

  it('编辑发 PUT JSON', async () => {
    fetchMock.mockReturnValueOnce(reply(capability()));
    await updateCapability('cap_1', DRAFT);
    expect(fetchMock).toHaveBeenCalledWith('/api/capabilities/cap_1', {
      method: 'PUT',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(DRAFT),
    });
  });

  it('删除不解析 204 正文', async () => {
    fetchMock.mockReturnValueOnce(reply(null, 204));
    await expect(deleteCapability('cap_1')).resolves.toBeUndefined();
    expect(fetchMock).toHaveBeenCalledWith('/api/capabilities/cap_1', { method: 'DELETE' });
  });

  it('删除 409 把 detail 带进 ApiError', async () => {
    fetchMock.mockReturnValueOnce(
      reply({ detail: { code: 'capability_binding_conflict', message: '仍有绑定' } }, 409),
    );
    await expect(deleteCapability('cap_1')).rejects.toMatchObject({
      name: 'ApiError',
      status: 409,
      message: '仍有绑定',
    });
  });

  it('探测走 POST /probe', async () => {
    fetchMock.mockReturnValueOnce(reply({ tools: [] }));
    await probeCapability('cap_1');
    expect(fetchMock).toHaveBeenCalledWith('/api/capabilities/cap_1/probe', {
      method: 'POST',
      headers: undefined,
      body: undefined,
    });
  });

  it('启用带默认 global 范围', async () => {
    fetchMock.mockReturnValueOnce(reply(capability({ enabled: true })));
    await enableCapability('cap_1');
    expect(fetchMock).toHaveBeenCalledWith('/api/capabilities/cap_1/enable', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ scope: 'global', scope_id: '' }),
    });
  });

  it('停用可带会话范围', async () => {
    fetchMock.mockReturnValueOnce(reply(capability()));
    await disableCapability('cap_1', 'session', 'sess-1');
    expect(fetchMock).toHaveBeenCalledWith('/api/capabilities/cap_1/disable', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ scope: 'session', scope_id: 'sess-1' }),
    });
  });

  it('绑定走 PUT /binding', async () => {
    fetchMock.mockReturnValueOnce(reply(capability()));
    await setCapabilityBinding('cap_1', { scope: 'session', scope_id: 'sess-1', enabled: false });
    expect(fetchMock).toHaveBeenCalledWith('/api/capabilities/cap_1/binding', {
      method: 'PUT',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ scope: 'session', scope_id: 'sess-1', enabled: false }),
    });
  });
});

describe('生效集合与技能导入', () => {
  it('effective 带上 session_id 与 profile', async () => {
    fetchMock.mockReturnValueOnce(reply({ tools: [], skills: [], hidden: [] }));
    await fetchEffectiveCapabilities('sess-1', 'readonly');
    expect(fetchMock).toHaveBeenCalledWith(
      '/api/capabilities/effective?session_id=sess-1&profile=readonly',
    );
  });

  it('导入技能用 FormData，不手写 Content-Type', async () => {
    const form = new FormData();
    form.append('file', new File(['zip'], 'skill.zip'));
    fetchMock.mockReturnValueOnce(reply(capability({ kind: 'skill' }), 201));
    await importSkill(form);
    const [url, init] = fetchMock.mock.calls[0] as [string, RequestInit];
    expect(url).toBe('/api/capabilities/skills/import');
    expect(init.method).toBe('POST');
    expect(init.body).toBe(form);
    expect(init.headers).toBeUndefined();
  });

  it('导入失败时解析 detail.message', async () => {
    fetchMock.mockReturnValueOnce(
      reply({ detail: { code: 'capability_skill_invalid', message: '缺少 SKILL.md' } }, 422),
    );
    await expect(importSkill(new FormData())).rejects.toBeInstanceOf(ApiError);
    await expect(
      (async () => {
        fetchMock.mockReturnValueOnce(
          reply({ detail: { code: 'capability_skill_invalid', message: '缺少 SKILL.md' } }, 422),
        );
        return importSkill(new FormData());
      })(),
    ).rejects.toMatchObject({ status: 422, message: '缺少 SKILL.md' });
  });

  it('detail 解析失败时退回状态码文案', async () => {
    fetchMock.mockReturnValueOnce(
      Promise.resolve({
        ok: false,
        status: 500,
        json: async () => Promise.reject(new Error('x')),
      } as unknown as Response),
    );
    await expect(importSkill(new FormData())).rejects.toMatchObject({ status: 500 });
  });
});

describe('详情响应形状', () => {
  it('audit 与工具字段原样透传', async () => {
    const detail: CapabilityDetail = {
      ...capability({ tool_count: 1, tools: [{ name: 'echo', exposed: 'mcp__x__echo', description: 'e', read_only: true }] }),
      audit: [{ id: 2, action: 'probe', actor: 'local', detail: { ok: true }, at: 'now' }],
    };
    fetchMock.mockReturnValueOnce(reply(detail));
    const result = await fetchCapability('cap_1');
    expect(result.audit).toHaveLength(1);
    expect(result.tools[0].exposed).toBe('mcp__x__echo');
  });
});
