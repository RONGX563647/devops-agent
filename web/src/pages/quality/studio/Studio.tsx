import { CasesPanel } from './CasesPanel';
import { ModelCard } from './ModelCard';

export function Studio() {
  return (
    <div className="oj-view">
      <ModelCard />
      <CasesPanel />
    </div>
  );
}
