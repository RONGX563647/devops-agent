/** 技能导入：zip 上传或服务器本地路径；导入后只预览，不自动启用。 */
import { useId, useState } from 'react';
import type { FormEvent } from 'react';
import { importSkill } from '../../api/capabilities';
import type { CapabilityItem, CapabilityPlacement } from '../../types/capability';

interface Props {
  /** 导入成功后的刷新回调；预览本身留在表单里。 */
  onImported: () => void | Promise<void>;
}

const PLACEMENTS: { value: CapabilityPlacement; label: string }[] = [
  { value: 'local', label: '本机' },
  { value: 'opensandbox', label: '沙箱' },
  { value: 'auto', label: '自动' },
];

function describe(error: unknown): string {
  return error instanceof Error ? error.message : '导入失败';
}

export function SkillImport({ onImported }: Props) {
  const uid = useId();
  const [source, setSource] = useState<'upload' | 'path'>('upload');
  const [placement, setPlacement] = useState<CapabilityPlacement>('local');
  const [file, setFile] = useState<File | null>(null);
  const [localPath, setLocalPath] = useState('');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const [preview, setPreview] = useState<CapabilityItem | null>(null);

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setError('');
    if (source === 'upload' && !file) {
      setError('请选择要上传的 zip 文件');
      return;
    }
    if (source === 'path' && !localPath.trim()) {
      setError('请填写服务器本地路径');
      return;
    }
    const form = new FormData();
    form.append('source', source);
    form.append('placement', placement);
    if (source === 'upload' && file) form.append('file', file);
    if (source === 'path') form.append('path', localPath.trim());
    setBusy(true);
    try {
      const item = await importSkill(form);
      setPreview(item);
      await onImported();
    } catch (err) {
      setPreview(null);
      setError(describe(err));
    } finally {
      setBusy(false);
    }
  }

  const fileCount = preview?.spec.file_manifest?.length ?? 0;

  return (
    <form className="cap-form cap-import" onSubmit={(event) => void submit(event)}>
      <h3>导入技能</h3>
      <fieldset className="cap-fieldset">
        <legend>来源</legend>
        <div className="cap-radio-row">
          <label className="cap-radio">
            <input
              type="radio"
              name={`${uid}-source`}
              value="upload"
              checked={source === 'upload'}
              onChange={() => setSource('upload')}
            />
            <span>上传 zip</span>
          </label>
          <label className="cap-radio">
            <input
              type="radio"
              name={`${uid}-source`}
              value="path"
              checked={source === 'path'}
              onChange={() => setSource('path')}
            />
            <span>本地路径</span>
          </label>
        </div>
      </fieldset>

      {source === 'upload' ? (
        <div className="cap-field" key="upload">
          <label htmlFor={`${uid}-zip`}>zip 文件</label>
          <input
            id={`${uid}-zip`}
            type="file"
            accept=".zip,application/zip"
            onChange={(event) => setFile(event.target.files?.[0] ?? null)}
          />
          <span className="cap-hint">包内需包含 SKILL.md；上传后会校验文件清单与路径穿越。</span>
        </div>
      ) : (
        <div className="cap-field" key="path">
          <label htmlFor={`${uid}-path`}>服务器路径</label>
          <input
            id={`${uid}-path`}
            value={localPath}
            autoComplete="off"
            spellCheck={false}
            aria-describedby={`${uid}-path-hint`}
            onChange={(event) => setLocalPath(event.target.value)}
          />
          <span className="cap-hint" id={`${uid}-path-hint`}>
            路径导入需部署开启 capability.allow_path_import，且只能在 skill_roots 白名单内生效。
          </span>
        </div>
      )}

      <div className="cap-field">
        <label htmlFor={`${uid}-placement`}>执行位置</label>
        <select
          id={`${uid}-placement`}
          value={placement}
          onChange={(event) => setPlacement(event.target.value as CapabilityPlacement)}
        >
          {PLACEMENTS.map((option) => (
            <option key={option.value} value={option.value}>
              {option.label}
            </option>
          ))}
        </select>
      </div>

      <div className="cap-form-actions">
        <button type="submit" className="primary-btn" disabled={busy}>
          {busy ? '导入中…' : '导入并预览'}
        </button>
      </div>

      {error && (
        <p className="error-text" role="alert">
          {error}
        </p>
      )}

      {preview && (
        <section className="cap-preview" aria-label="导入预览">
          <h4>导入预览</h4>
          <dl className="cap-kv">
            <dt>名称</dt>
            <dd className="mono">{preview.name}</dd>
            <dt>描述</dt>
            <dd>{preview.description || '—'}</dd>
            <dt>文件数</dt>
            <dd>{fileCount}</dd>
            <dt>含脚本</dt>
            <dd>{preview.spec.has_scripts ? '是（启用前需确认）' : '否'}</dd>
            <dt>依赖工具</dt>
            <dd>{preview.spec.required_tools?.join('、') || '无'}</dd>
          </dl>
          <p className="hint">
            导入后「未启用」：到列表里打开开关才会进入下一轮装配。含脚本的技能启用前需确认脚本会以当前权限档位执行。
          </p>
        </section>
      )}
    </form>
  );
}
