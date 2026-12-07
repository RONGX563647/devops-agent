import { Link, useParams } from 'react-router-dom';
import { RunTrace } from '../workspace/RunTrace';

export function RunDetail() {
  const { id } = useParams();
  const runId = Number(id);

  return (
    <div className="page">
      <h1>Trace 详情 · run #{runId}</h1>
      <p className="subtitle">
        <Link to="/runs">← 运行列表</Link>
      </p>
      <RunTrace runId={runId} />
    </div>
  );
}
