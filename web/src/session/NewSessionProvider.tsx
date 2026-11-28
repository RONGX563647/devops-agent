import { createContext, lazy, Suspense, useCallback, useContext, useEffect, useMemo, useState } from 'react';

// 面板只在第一次打开时加载：命令面板的 Radix/cmdk 依赖不进首屏。
const NewSessionDialog = lazy(() =>
  import('./NewSessionDialog').then((module) => ({ default: module.NewSessionDialog })),
);

interface NewSessionContextValue {
  /** 打开命令面板；传 workspaceId 可跳过第一步。 */
  openNewSession: (workspaceId?: string) => void;
}

const NOOP: NewSessionContextValue = { openNewSession: () => undefined };
const NewSessionContext = createContext<NewSessionContextValue>(NOOP);

export function NewSessionProvider({ children }: { children: React.ReactNode }) {
  const [open, setOpen] = useState(false);
  const [preselect, setPreselect] = useState<string | undefined>(undefined);

  const openNewSession = useCallback((workspaceId?: string) => {
    setPreselect(workspaceId);
    setOpen(true);
  }, []);

  useEffect(() => {
    function onKeyDown(event: KeyboardEvent) {
      if ((event.metaKey || event.ctrlKey) && event.key.toLowerCase() === 'k') {
        event.preventDefault();
        setPreselect(undefined);
        setOpen(true);
      }
    }
    document.addEventListener('keydown', onKeyDown);
    return () => document.removeEventListener('keydown', onKeyDown);
  }, []);

  const value = useMemo(() => ({ openNewSession }), [openNewSession]);

  return (
    <NewSessionContext.Provider value={value}>
      {children}
      {open ? (
        <Suspense fallback={null}>
          <NewSessionDialog
            open={open}
            onOpenChange={(next) => {
              setOpen(next);
              if (!next) setPreselect(undefined);
            }}
            preselect={preselect}
          />
        </Suspense>
      ) : null}
    </NewSessionContext.Provider>
  );
}

export function useNewSession(): NewSessionContextValue {
  return useContext(NewSessionContext);
}
