"use client";

import { useState, useEffect, useCallback, useMemo } from "react";
import {
  ReactFlow,
  Background,
  Controls,
  MiniMap,
  Handle,
  Position,
  type Node as FlowNode,
  type Edge,
} from "@xyflow/react";
import "@xyflow/react/dist/style.css";
import {
  Brain,
  Search,
  RefreshCw,
  ChevronDown,
  ChevronRight,
  X,
  MessageSquare,
  Send,
  Layers,
  FileText,
} from "lucide-react";

interface TreeNode {
  id: string;
  text: string;
  full_text: string;
  node_type: "root" | "summary" | "leaf";
  parent_id: string | null;
  layer: number;
  importance: number;
  knowledge_type: string;
  children_count: number;
  created_at: string | null;
}

interface TreeData {
  nodes: TreeNode[];
  total: number;
  by_type: Record<string, number>;
  layers: number;
}

const LAYER_COLORS: Record<string, { bg: string; border: string; badge: string }> = {
  root: { bg: "bg-gray-900 dark:bg-gray-100", border: "border-orange-500", badge: "bg-orange-500 text-white" },
  summary: { bg: "bg-blue-50 dark:bg-blue-950", border: "border-blue-400", badge: "bg-blue-500 text-white" },
  leaf: { bg: "bg-amber-50 dark:bg-amber-950", border: "border-amber-300", badge: "bg-amber-500 text-white" },
};

function TreeNodeComponent({ data }: { data: TreeNode & { onSelect: (n: TreeNode) => void; expanded: boolean; onToggle: () => void; childCount: number } }) {
  const colors = LAYER_COLORS[data.node_type] || LAYER_COLORS.leaf;
  const isRoot = data.node_type === "root";

  return (
    <div
      className={`rounded-lg border-2 ${colors.border} ${colors.bg} shadow-md cursor-pointer hover:shadow-lg transition-shadow`}
      style={{ width: 260, padding: "10px 12px" }}
      onClick={() => data.onSelect(data)}
    >
      <Handle type="target" position={Position.Top} className="!bg-gray-400 !w-2 !h-2" />

      <div className="flex items-center gap-2 mb-1">
        <span className={`text-[10px] font-bold px-1.5 py-0.5 rounded ${colors.badge}`}>
          {isRoot ? "ROOT" : data.node_type === "summary" ? `L${data.layer}` : "L0"}
        </span>
        {data.childCount > 0 && (
          <button
            onClick={(e) => { e.stopPropagation(); data.onToggle(); }}
            className="p-0.5 rounded hover:bg-black/10"
          >
            {data.expanded ? <ChevronDown className="w-3 h-3" /> : <ChevronRight className="w-3 h-3" />}
          </button>
        )}
        <span className="text-[10px] text-gray-400 ml-auto">{data.childCount > 0 ? `${data.childCount} children` : ""}</span>
      </div>

      <p className={`text-xs leading-relaxed ${isRoot ? "text-white dark:text-gray-900 font-medium" : "text-gray-800 dark:text-gray-200"}`}>
        {data.text.slice(0, 100)}{data.text.length > 100 ? "..." : ""}
      </p>

      <Handle type="source" position={Position.Bottom} className="!bg-gray-400 !w-2 !h-2" />
    </div>
  );
}

const nodeTypes = { treeNode: TreeNodeComponent };

export default function KnowledgePage() {
  const [treeData, setTreeData] = useState<TreeData | null>(null);
  const [loading, setLoading] = useState(true);
  const [selectedNode, setSelectedNode] = useState<TreeNode | null>(null);
  const [expandedNodes, setExpandedNodes] = useState<Set<string>>(new Set());

  // Q&A
  const [qaOpen, setQaOpen] = useState(false);
  const [qaQuestion, setQaQuestion] = useState("");
  const [qaAnswer, setQaAnswer] = useState("");
  const [qaLoading, setQaLoading] = useState(false);

  const fetchTree = useCallback(async () => {
    setLoading(true);
    try {
      const res = await fetch(
        "/api/v1/knowledge/default?action=tree"
      );
      if (res.ok) {
        const data = await res.json();
        setTreeData(data.result);
        // Auto-expand root
        const root = (data.result?.nodes || []).find((n: TreeNode) => n.node_type === "root");
        if (root) setExpandedNodes(new Set([root.id]));
      }
    } catch (err) {
      console.error("Failed to fetch tree:", err);
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => { fetchTree(); }, [fetchTree]);

  const toggleNode = useCallback((id: string) => {
    setExpandedNodes(prev => {
      const next = new Set(prev);
      if (next.has(id)) next.delete(id);
      else next.add(id);
      return next;
    });
  }, []);

  const hasTreeHierarchy = treeData ? (treeData.by_type.root || 0) > 0 : false;

  // Build ReactFlow nodes and edges from tree data
  const { flowNodes, flowEdges } = useMemo(() => {
    if (!treeData) return { flowNodes: [], flowEdges: [] };

    const nodes: FlowNode[] = [];
    const edges: Edge[] = [];
    const allNodes = treeData.nodes;

    const childrenMap: Record<string, TreeNode[]> = {};
    for (const n of allNodes) {
      if (n.parent_id) {
        if (!childrenMap[n.parent_id]) childrenMap[n.parent_id] = [];
        childrenMap[n.parent_id].push(n);
      }
    }

    const root = allNodes.find(n => n.node_type === "root");

    if (root) {
      // Hierarchical mode: BFS from root, expand/collapse
      const visibleIds = new Set<string>();
      visibleIds.add(root.id);
      const queue = [root.id];
      while (queue.length > 0) {
        const parentId = queue.shift()!;
        if (expandedNodes.has(parentId)) {
          const children = childrenMap[parentId] || [];
          for (const child of children.slice(0, 20)) {
            visibleIds.add(child.id);
            queue.push(child.id);
          }
        }
      }

      const layerNodes: Record<number, TreeNode[]> = {};
      for (const n of allNodes) {
        if (!visibleIds.has(n.id)) continue;
        const layer = n.layer;
        if (!layerNodes[layer]) layerNodes[layer] = [];
        layerNodes[layer].push(n);
      }

      const NODE_WIDTH = 280;
      const NODE_HEIGHT = 90;
      const H_GAP = 20;
      const V_GAP = 120;

      const maxLayer = Math.max(...Object.keys(layerNodes).map(Number), 0);

      for (const [layerStr, lNodes] of Object.entries(layerNodes)) {
        const layer = Number(layerStr);
        const y = (maxLayer - layer) * (NODE_HEIGHT + V_GAP);
        const totalWidth = lNodes.length * (NODE_WIDTH + H_GAP);
        const startX = -totalWidth / 2;

        for (let i = 0; i < lNodes.length; i++) {
          const n = lNodes[i];
          const childCount = (childrenMap[n.id] || []).length;

          nodes.push({
            id: n.id,
            type: "treeNode",
            position: { x: startX + i * (NODE_WIDTH + H_GAP), y },
            data: {
              ...n,
              onSelect: setSelectedNode,
              expanded: expandedNodes.has(n.id),
              onToggle: () => toggleNode(n.id),
              childCount,
            },
          });

          if (n.parent_id && visibleIds.has(n.parent_id)) {
            edges.push({
              id: `${n.parent_id}-${n.id}`,
              source: n.parent_id,
              target: n.id,
              style: { stroke: "#94a3b8", strokeWidth: 1.5 },
              type: "smoothstep",
            });
          }
        }
      }
    } else if (allNodes.length > 0) {
      // Flat mode: no hierarchy, lay out leaves in a grid
      const COLS = Math.min(6, Math.ceil(Math.sqrt(allNodes.length)));
      const NODE_WIDTH = 280;
      const NODE_HEIGHT = 90;
      const H_GAP = 20;
      const V_GAP = 30;
      const visible = allNodes.slice(0, 60);

      for (let i = 0; i < visible.length; i++) {
        const n = visible[i];
        const col = i % COLS;
        const row = Math.floor(i / COLS);
        nodes.push({
          id: n.id,
          type: "treeNode",
          position: {
            x: col * (NODE_WIDTH + H_GAP),
            y: row * (NODE_HEIGHT + V_GAP),
          },
          data: {
            ...n,
            onSelect: setSelectedNode,
            expanded: false,
            onToggle: () => {},
            childCount: 0,
          },
        });
      }
    }

    return { flowNodes: nodes, flowEdges: edges };
  }, [treeData, expandedNodes, toggleNode]);

  const askQuestion = async () => {
    if (!qaQuestion.trim()) return;
    setQaLoading(true);
    try {
      const res = await fetch(
        `/api/v1/knowledge/default?action=search&q=${encodeURIComponent(qaQuestion)}&limit=3`
      );
      if (res.ok) {
        const data = await res.json();
        const items = data.result || [];
        setQaAnswer(items.length > 0
          ? items.map((n: Record<string, unknown>, i: number) => `**[${i+1}]** ${String(n.text || "").slice(0, 300)}`).join("\n\n---\n\n")
          : "No relevant knowledge found."
        );
      }
    } catch { setQaAnswer("Search failed."); }
    finally { setQaLoading(false); }
  };

  return (
    <div className="flex h-[calc(100vh-4rem)]">
      {/* Tree visualization */}
      <div className="flex-1 relative">
        {/* Header overlay */}
        <div className="absolute top-4 left-4 z-10 flex items-center gap-3">
          <div className="bg-white/90 dark:bg-gray-900/90 backdrop-blur rounded-xl px-4 py-2.5 shadow-lg border border-gray-200 dark:border-gray-700">
            <div className="flex items-center gap-2">
              <Brain className="w-5 h-5 text-blue-600" />
              <span className="font-semibold text-sm">Knowledge Tree</span>
              {treeData && (
                <span className="text-xs text-gray-500 ml-2">
                  {treeData.by_type.root || 0} root · {treeData.by_type.summary || 0} summaries · {treeData.by_type.leaf || 0} leaves
                </span>
              )}
            </div>
          </div>
          <button
            onClick={() => setQaOpen(!qaOpen)}
            className="bg-blue-600 text-white px-3 py-2 rounded-xl shadow-lg text-sm flex items-center gap-1.5 hover:bg-blue-700"
          >
            <MessageSquare className="w-4 h-4" /> Ask
          </button>
          <button onClick={fetchTree} className="bg-white/90 dark:bg-gray-900/90 p-2 rounded-xl shadow-lg border border-gray-200 dark:border-gray-700">
            <RefreshCw className={`w-4 h-4 ${loading ? "animate-spin" : ""}`} />
          </button>
        </div>

        {/* Q&A overlay */}
        {qaOpen && (
          <div className="absolute top-16 left-4 z-10 w-96 bg-white dark:bg-gray-900 rounded-xl shadow-xl border border-gray-200 dark:border-gray-700 p-4">
            <div className="flex items-center justify-between mb-2">
              <span className="text-sm font-medium">Ask Knowledge Base</span>
              <button onClick={() => setQaOpen(false)}><X className="w-4 h-4" /></button>
            </div>
            <div className="flex gap-2">
              <input value={qaQuestion} onChange={e => setQaQuestion(e.target.value)}
                onKeyDown={e => e.key === "Enter" && askQuestion()}
                placeholder="What is our refund policy?"
                className="flex-1 px-3 py-2 text-sm rounded-lg border border-gray-200 dark:border-gray-700 bg-gray-50 dark:bg-gray-950" />
              <button onClick={askQuestion} disabled={qaLoading} className="px-3 py-2 bg-blue-600 text-white rounded-lg">
                <Send className="w-4 h-4" />
              </button>
            </div>
            {qaAnswer && <div className="mt-3 p-3 bg-gray-50 dark:bg-gray-950 rounded-lg text-xs whitespace-pre-wrap max-h-48 overflow-auto">{qaAnswer}</div>}
          </div>
        )}

        {loading ? (
          <div className="flex items-center justify-center h-full text-gray-500">Loading tree...</div>
        ) : !treeData || (flowNodes.length === 0 && treeData.total === 0) ? (
          <div className="flex items-center justify-center h-full text-gray-500">
            <div className="text-center">
              <Brain className="w-12 h-12 mx-auto mb-3 text-gray-300" />
              <p>No knowledge ingested yet.</p>
            </div>
          </div>
        ) : (
          <>
            {!hasTreeHierarchy && treeData.total > 0 && (
              <div className="absolute bottom-6 left-1/2 -translate-x-1/2 z-10">
                <div className="bg-white/95 dark:bg-gray-900/95 backdrop-blur rounded-xl px-5 py-3 shadow-xl border border-blue-200 dark:border-blue-800 flex items-center gap-4">
                  <div className="text-sm text-gray-600 dark:text-gray-300">
                    <span className="font-medium">{treeData.total} leaves</span> — build the RAPTOR tree to cluster into a hierarchy
                  </div>
                  <button
                    onClick={async () => {
                      setLoading(true);
                      await fetch("/api/v1/knowledge/default?action=build-tree", { method: "POST" });
                      await fetchTree();
                    }}
                    className="px-4 py-2 bg-blue-600 text-white rounded-lg text-sm font-medium hover:bg-blue-700 whitespace-nowrap flex items-center gap-2"
                  >
                    <Layers className="w-4 h-4" /> Build Tree
                  </button>
                </div>
              </div>
            )}
            <ReactFlow
              nodes={flowNodes}
              edges={flowEdges}
              nodeTypes={nodeTypes}
              fitView
              minZoom={0.1}
              maxZoom={2}
              defaultEdgeOptions={{ type: "smoothstep" }}
            >
              <Background gap={20} size={1} />
              <Controls />
              <MiniMap
                nodeColor={(node) => {
                  const nt = (node.data as unknown as TreeNode)?.node_type;
                  return nt === "root" ? "#f97316" : nt === "summary" ? "#3b82f6" : "#f59e0b";
                }}
                pannable
                zoomable
              />
            </ReactFlow>
          </>
        )}
      </div>

      {/* Detail panel */}
      {selectedNode && (
        <div className="w-96 border-l border-gray-200 dark:border-gray-700 bg-white dark:bg-gray-900 overflow-auto">
          <div className="p-4 border-b border-gray-200 dark:border-gray-700 flex items-center justify-between">
            <div className="flex items-center gap-2">
              <span className={`text-xs font-bold px-2 py-0.5 rounded ${LAYER_COLORS[selectedNode.node_type]?.badge || "bg-gray-500 text-white"}`}>
                {selectedNode.node_type.toUpperCase()}
              </span>
              <span className="text-xs text-gray-500">Layer {selectedNode.layer}</span>
            </div>
            <button onClick={() => setSelectedNode(null)} className="p-1 hover:bg-gray-100 dark:hover:bg-gray-800 rounded">
              <X className="w-4 h-4" />
            </button>
          </div>
          <div className="p-4 space-y-4">
            <div>
              <div className="text-xs text-gray-500 mb-1">Importance</div>
              <div className="flex items-center gap-2">
                <div className="flex-1 h-2 bg-gray-100 dark:bg-gray-800 rounded-full overflow-hidden">
                  <div className={`h-full rounded-full ${selectedNode.importance >= 0.5 ? "bg-green-500" : "bg-amber-500"}`}
                    style={{ width: `${selectedNode.importance * 100}%` }} />
                </div>
                <span className="text-xs font-medium">{(selectedNode.importance * 100).toFixed(0)}%</span>
              </div>
            </div>
            {selectedNode.created_at && (
              <div>
                <div className="text-xs text-gray-500 mb-1">Created</div>
                <div className="text-sm text-gray-700 dark:text-gray-300">{selectedNode.created_at.slice(0, 10)}</div>
              </div>
            )}
            <div>
              <div className="text-xs text-gray-500 mb-1">Content</div>
              <div className="text-sm text-gray-800 dark:text-gray-200 whitespace-pre-wrap bg-gray-50 dark:bg-gray-950 p-3 rounded-lg border border-gray-100 dark:border-gray-800 max-h-96 overflow-auto">
                {selectedNode.full_text || selectedNode.text}
              </div>
            </div>
            <div>
              <div className="text-xs text-gray-500 mb-1">Node ID</div>
              <div className="text-xs font-mono text-gray-400 break-all">{selectedNode.id}</div>
            </div>
          </div>
        </div>
      )}
    </div>
  );
}
