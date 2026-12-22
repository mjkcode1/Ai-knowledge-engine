"use client";

import { useState, useEffect, useCallback } from "react";
import {
  ClipboardCheck,
  Check,
  X,
  ChevronDown,
  ChevronUp,
  RefreshCw,
  Clock,
  AlertTriangle,
  Sparkles,
} from "lucide-react";
import { clsx } from "clsx";

interface TeachingItem {
  id: string;
  team_id: string;
  channel_id?: string;
  knowledge_type: string;
  title: string;
  content: string;
  source_content?: string;
  confidence: number;
  status: "pending" | "approved" | "rejected";
  conflict_info?: string;
  created_at: string;
}

export default function TeachingQueuePage() {
  const [items, setItems] = useState<TeachingItem[]>([]);
  const [loading, setLoading] = useState(true);
  const [expandedId, setExpandedId] = useState<string | null>(null);
  const [actionLoading, setActionLoading] = useState<string | null>(null);

  const fetchItems = useCallback(async () => {
    setLoading(true);
    try {
      const res = await fetch(
        "/api/v1/teaching/default?status=pending&limit=50"
      );
      if (res.ok) {
        const data = await res.json();
        const result = data.result || data;
        setItems(result.items || []);
      }
    } catch {
      // services may not be running
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    fetchItems();
  }, [fetchItems]);

  const handleAction = async (
    itemId: string,
    action: "approve" | "reject"
  ) => {
    setActionLoading(itemId);
    try {
      const res = await fetch(`/api/v1/teaching/default/${itemId}/${action}`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
      });
      if (res.ok) {
        setItems((prev) => prev.filter((item) => item.id !== itemId));
      }
    } catch {
      // handle error
    } finally {
      setActionLoading(null);
    }
  };

  const getConfidenceBadge = (confidence: number) => {
    if (confidence > 0.8) {
      return (
        <span className="flex items-center gap-1 text-xs font-medium text-green-600 dark:text-green-400">
          <Sparkles className="w-3 h-3" />
          High confidence ({(confidence * 100).toFixed(0)}%)
        </span>
      );
    }
    if (confidence > 0.5) {
      return (
        <span className="flex items-center gap-1 text-xs font-medium text-yellow-600 dark:text-yellow-400">
          <Clock className="w-3 h-3" />
          Medium ({(confidence * 100).toFixed(0)}%)
        </span>
      );
    }
    return (
      <span className="flex items-center gap-1 text-xs font-medium text-red-600 dark:text-red-400">
        <AlertTriangle className="w-3 h-3" />
        Low confidence ({(confidence * 100).toFixed(0)}%)
      </span>
    );
  };

  return (
    <div className="p-8 max-w-5xl mx-auto space-y-6">
      <div className="flex items-center justify-between">
        <div className="flex items-center gap-3">
          <ClipboardCheck className="w-6 h-6 text-yellow-600" />
          <div>
            <h1 className="text-lg font-semibold text-gray-900 dark:text-white">
              Teaching Queue
            </h1>
            <p className="text-xs text-gray-500">
              Review and approve knowledge the agent has learned
            </p>
          </div>
        </div>
        <div className="flex items-center gap-3">
          <span className="text-sm text-gray-500">
            {items.length} pending
          </span>
          <button
            onClick={fetchItems}
            className="flex items-center gap-1.5 px-3 py-1.5 text-sm text-gray-600 dark:text-gray-400 border border-gray-200 dark:border-gray-700 rounded-lg hover:bg-gray-50 dark:hover:bg-gray-800"
          >
            <RefreshCw
              className={`w-3.5 h-3.5 ${loading ? "animate-spin" : ""}`}
            />
            Refresh
          </button>
        </div>
      </div>

      {loading && items.length === 0 ? (
        <div className="p-12 text-center text-sm text-gray-500">
          Loading teaching items...
        </div>
      ) : items.length === 0 ? (
        <div className="bg-white dark:bg-gray-900 border border-gray-200 dark:border-gray-800 rounded-xl p-12 text-center">
          <ClipboardCheck className="w-12 h-12 text-gray-300 dark:text-gray-700 mx-auto mb-3" />
          <h3 className="text-sm font-medium text-gray-900 dark:text-white mb-1">
            All caught up!
          </h3>
          <p className="text-xs text-gray-500">
            No pending teaching items to review.
          </p>
        </div>
      ) : (
        <div className="space-y-3">
          {items.map((item) => (
            <div
              key={item.id}
              className="bg-white dark:bg-gray-900 border border-gray-200 dark:border-gray-800 rounded-xl overflow-hidden shadow-sm"
            >
              {/* Header */}
              <div className="p-4">
                <div className="flex items-start justify-between gap-4">
                  <div className="flex-1 min-w-0">
                    <div className="flex items-center gap-2 mb-1">
                      <span className="text-xs px-1.5 py-0.5 rounded font-medium bg-gray-100 text-gray-700 dark:bg-gray-800 dark:text-gray-300">
                        {item.knowledge_type}
                      </span>
                      {getConfidenceBadge(item.confidence)}
                      {item.conflict_info && (
                        <span className="text-xs text-red-600 dark:text-red-400 flex items-center gap-1">
                          <AlertTriangle className="w-3 h-3" />
                          Conflict
                        </span>
                      )}
                    </div>
                    <h3 className="text-sm font-medium text-gray-900 dark:text-white">
                      {item.title || item.content.slice(0, 100)}
                    </h3>
                    <p className="text-xs text-gray-500 mt-1 line-clamp-2">
                      {item.content.slice(0, 200)}
                    </p>
                  </div>

                  <div className="flex items-center gap-2 flex-shrink-0">
                    <button
                      onClick={() => handleAction(item.id, "reject")}
                      disabled={actionLoading === item.id}
                      className="p-2 rounded-lg border border-gray-200 dark:border-gray-700 text-red-600 hover:bg-red-50 dark:hover:bg-red-900/20 transition-colors disabled:opacity-50"
                      title="Reject"
                    >
                      <X className="w-4 h-4" />
                    </button>
                    <button
                      onClick={() => handleAction(item.id, "approve")}
                      disabled={actionLoading === item.id}
                      className="p-2 rounded-lg bg-green-600 text-white hover:bg-green-700 transition-colors disabled:opacity-50"
                      title="Approve"
                    >
                      <Check className="w-4 h-4" />
                    </button>
                    <button
                      onClick={() =>
                        setExpandedId(
                          expandedId === item.id ? null : item.id
                        )
                      }
                      className="p-2 rounded-lg border border-gray-200 dark:border-gray-700 text-gray-500 hover:bg-gray-50 dark:hover:bg-gray-800 transition-colors"
                    >
                      {expandedId === item.id ? (
                        <ChevronUp className="w-4 h-4" />
                      ) : (
                        <ChevronDown className="w-4 h-4" />
                      )}
                    </button>
                  </div>
                </div>
              </div>

              {/* Expanded Details */}
              {expandedId === item.id && (
                <div className="border-t border-gray-200 dark:border-gray-800 p-4 bg-gray-50 dark:bg-gray-950/50 space-y-3">
                  <div>
                    <h4 className="text-xs font-medium text-gray-500 uppercase tracking-wide mb-1">
                      Full Content
                    </h4>
                    <div className="text-sm text-gray-700 dark:text-gray-300 whitespace-pre-wrap bg-white dark:bg-gray-900 p-3 rounded-lg border border-gray-200 dark:border-gray-800">
                      {item.content}
                    </div>
                  </div>

                  {item.source_content && (
                    <div>
                      <h4 className="text-xs font-medium text-gray-500 uppercase tracking-wide mb-1">
                        Source Message
                      </h4>
                      <div className="text-sm text-gray-700 dark:text-gray-300 whitespace-pre-wrap bg-white dark:bg-gray-900 p-3 rounded-lg border border-gray-200 dark:border-gray-800 italic">
                        {item.source_content}
                      </div>
                    </div>
                  )}

                  {item.conflict_info && (
                    <div>
                      <h4 className="text-xs font-medium text-red-500 uppercase tracking-wide mb-1">
                        Conflict Details
                      </h4>
                      <div className="text-sm text-red-700 dark:text-red-300 bg-red-50 dark:bg-red-900/20 p-3 rounded-lg border border-red-200 dark:border-red-800">
                        {item.conflict_info}
                      </div>
                    </div>
                  )}

                  <div className="flex items-center gap-4 text-xs text-gray-500">
                    <span>
                      Created:{" "}
                      {new Date(item.created_at).toLocaleString()}
                    </span>
                    {item.channel_id && (
                      <span>Channel: #{item.channel_id}</span>
                    )}
                  </div>
                </div>
              )}
            </div>
          ))}
        </div>
      )}
    </div>
  );
}
