/** 内容加载占位：先占住布局高度，数据回来时页面不跳。 */
export function Skeleton({ lines = 3 }: { lines?: number }) {
  return (
    <div className="skeleton-stack" aria-busy="true" aria-label="正在加载">
      {Array.from({ length: lines }, (_, index) => (
        <span
          key={index}
          className={`skeleton-line${index === lines - 1 ? ' is-short' : ''}`}
        />
      ))}
    </div>
  );
}
