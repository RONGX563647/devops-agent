import { useRef, useState } from 'react';
import { deleteAttachment, uploadAttachment } from '../../api/client';
import type { PendingAttachment } from '../../types';
import { newId } from '../id';

export function useAttachments() {
  const [files, setFiles] = useState<PendingAttachment[]>([]);
  const fileInputRef = useRef<HTMLInputElement | null>(null);
  const ready = files.filter((item) => item.status === 'ok');

  async function uploadOne(file: File, key: string) {
    try {
      const saved = await uploadAttachment(file);
      setFiles((prev) => prev.map((item) => (item.key === key ? { ...saved, key } : item)));
    } catch (error) {
      const problem = error instanceof Error ? error.message : '上传失败';
      setFiles((prev) =>
        prev.map((item) => (item.key === key ? { ...item, status: 'error', problem } : item)),
      );
    }
  }

  function addFiles(picked: FileList | null) {
    if (!picked || picked.length === 0) return;
    const chosen = Array.from(picked);
    const placeholders: PendingAttachment[] = chosen.map((file) => ({
      key: newId('att'),
      id: '',
      name: file.name,
      size: file.size,
      suffix: '',
      chars: 0,
      truncated: false,
      status: 'uploading',
    }));
    setFiles((prev) => [...prev, ...placeholders]);
    void Promise.all(chosen.map((file, index) => uploadOne(file, placeholders[index].key)));
  }

  function removeFile(key: string) {
    const target = files.find((item) => item.key === key);
    setFiles((prev) => prev.filter((item) => item.key !== key));
    if (target?.id) void deleteAttachment(target.id);
  }

  function clear() {
    setFiles([]);
  }

  return { files, ready, fileInputRef, addFiles, removeFile, clear };
}
