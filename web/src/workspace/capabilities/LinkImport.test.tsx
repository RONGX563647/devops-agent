// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { importCapabilityLink } from '../../api/capabilities';
import { LinkImport } from './LinkImport';

vi.mock('../../api/capabilities', () => ({
  importCapabilityLink: vi.fn(),
}));

const importMock = vi.mocked(importCapabilityLink);
const onImported = vi.fn(() => Promise.resolve());

beforeEach(() => {
  importMock.mockReset();
  onImported.mockClear();
});

afterEach(cleanup);

describe('LinkImport', () => {
  it('提交链接后逐项展示成功与失败', async () => {
    importMock.mockResolvedValue({
      kind: 'mcp',
      items: [
        { name: 'sentry', active: true },
        { name: 'broken', error: '缺少 url', error_code: 'capability_link_invalid' },
      ],
    });
    render(<LinkImport onImported={onImported} />);

    fireEvent.change(screen.getByLabelText('链接'), {
      target: { value: 'mcp+https://example.com/mcp.json' },
    });
    fireEvent.click(screen.getByRole('button', { name: '导入并开启' }));

    await waitFor(() => expect(screen.getByText('sentry')).toBeTruthy());
    expect(screen.getByText('已开启')).toBeTruthy();
    expect(screen.getByText(/缺少 url/)).toBeTruthy();
    expect(importMock).toHaveBeenCalledWith(
      expect.objectContaining({ link: 'mcp+https://example.com/mcp.json', scope: 'global' }),
    );
    expect(onImported).toHaveBeenCalled();
  });

  it('接口失败时展示错误且不宣称成功', async () => {
    importMock.mockRejectedValue(new Error('链接不能指向内网或本机'));
    render(<LinkImport onImported={onImported} />);

    fireEvent.change(screen.getByLabelText('链接'), {
      target: { value: 'https://127.0.0.1/a.zip' },
    });
    fireEvent.click(screen.getByRole('button', { name: '导入并开启' }));

    await waitFor(() => expect(screen.getByRole('alert').textContent).toContain('内网'));
    expect(screen.queryByText('已开启')).toBeNull();
  });
});
