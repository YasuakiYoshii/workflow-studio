import { useCanvasStore } from '@/features/canvas/store';
import type { StudioFlowNode } from '@/shared/lib/layout';
import { Handle, type NodeProps, Position } from '@xyflow/react';

export function WorkflowNodeCard({ id, data, selected }: NodeProps<StudioFlowNode>) {
  const status = useCanvasStore((s) => s.nodeStatuses[id]);

  return (
    <div
      className="wf-node-card"
      data-selected={selected ? 'true' : 'false'}
      data-status={status ?? 'idle'}
    >
      <Handle type="target" position={Position.Left} />
      <div className="wf-node-header">
        <span className="wf-badge">{data.nodeType}</span>
        {status && <span className="wf-badge">{status}</span>}
      </div>
      <div style={{ fontWeight: 600, fontSize: '0.9rem' }}>{data.label}</div>
      <div
        style={{
          fontSize: '0.75rem',
          color: 'var(--text-muted)',
          overflow: 'hidden',
          textOverflow: 'ellipsis',
          whiteSpace: 'nowrap',
        }}
      >
        {data.subtitle}
      </div>
      <Handle type="source" position={Position.Right} />
    </div>
  );
}
