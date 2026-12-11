import { create } from 'zustand';

export type LiveNodeStatus = 'pending' | 'running' | 'succeeded' | 'failed' | 'skipped';

type SelectedEdgeRef = {
  source: string;
  target: string;
};

type CanvasState = {
  selectedNodeId: string | null;
  selectedEdge: SelectedEdgeRef | null;
  nodeStatuses: Record<string, LiveNodeStatus>;
  setSelectedNodeId: (id: string | null) => void;
  setSelectedEdge: (edge: SelectedEdgeRef | null) => void;
  setNodeStatuses: (statuses: Record<string, LiveNodeStatus>) => void;
  resetStatuses: () => void;
};

export const useCanvasStore = create<CanvasState>((set) => ({
  selectedNodeId: null,
  selectedEdge: null,
  nodeStatuses: {},
  setSelectedNodeId: (id) => set({ selectedNodeId: id, selectedEdge: id ? null : undefined }),
  setSelectedEdge: (edge) =>
    set((state) => ({
      selectedEdge: edge,
      selectedNodeId: edge ? null : state.selectedNodeId,
    })),
  setNodeStatuses: (statuses) => set({ nodeStatuses: statuses }),
  resetStatuses: () => set({ nodeStatuses: {} }),
}));
