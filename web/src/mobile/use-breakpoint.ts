import { useEffect, useState } from 'react';

/** 订阅 media query；SSR / jsdom 没有 matchMedia 时返回 false。 */
export function useMediaQuery(query: string): boolean {
  const [matches, setMatches] = useState(() => {
    if (typeof window === 'undefined' || typeof window.matchMedia !== 'function') return false;
    return window.matchMedia(query).matches;
  });

  useEffect(() => {
    if (typeof window === 'undefined' || typeof window.matchMedia !== 'function') return;
    const media = window.matchMedia(query);
    const update = () => setMatches(media.matches);
    update();
    media.addEventListener('change', update);
    return () => media.removeEventListener('change', update);
  }, [query]);

  return matches;
}

/** 与 mobile.css 的断点保持一致：<768 走独立移动壳。 */
export function useIsMobile(): boolean {
  return useMediaQuery('(max-width: 767px)');
}
