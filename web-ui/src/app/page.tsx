"use client";

import Link from "next/link";
import {
  Brain,
  MessageSquare,
  BookOpen,
  Activity,
  TrendingUp,
  Clock,
  CheckCircle,
  XCircle,
  RefreshCw,
  ClipboardCheck,
  BarChart3,
  Hash,
} from "lucide-react";
import { useState, useEffect, useCallback } from "react";

interface DashboardStats {
  total_channels: number;
  total_knowledge_nodes: number;
  questions_answered_today: number;
  teaching_items_pending: number;
  avg_confidence: number;
  active_channels: number;
}

interface RecentEvent {
  id: string;
  event_type: string;
  channel_id?: string;
  metadata: Record<string, unknown>;
  created_at: string;
}

export default function DashboardPage() {
  const [stats, setStats] = useState<DashboardStats | null>(null);
  const [events, setEvents] = useState<RecentEvent[]>([]);
  const [loading, setLoading] = useState(true);

  const fetchData = useCallback(async () => {
    setLoading(true);
    try {
      const [statsRes, eventsRes] = await Promise.allSettled([
        fetch("/api/v1/knowledge/default?action=stats")
          .then((r) => r.ok ? r.json() : null)
          .then((d) => {
            if (!d?.result) return null;
            const s = d.result;
            return {
              total_channels: 1,
              total_knowledge_nodes: s.total_nodes || 0,
              questions_answered_today: 0,
              teaching_items_pending: 0,
              avg_confidence: s.avg_importance || 0,
              active_channels: 1,
            };
          }),
        Promise.resolve({ result: [], total: 0 }),
      ]);

      if (statsRes.status === "fulfilled" && statsRes.value) {
        setStats(statsRes.value);
      }
      if (eventsRes.status === "fulfilled" && eventsRes.value) {
        // eslint-disable-next-line @typescript-eslint/no-explicit-any
        const ev = eventsRes.value as any;
        setEvents(ev?.result || ev?.events || []);
      }
    } catch {
      // services may not be running
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    fetchData();
  }, [fetchData]);

  const formatRelativeTime = (timestamp: string) => {
    const now = Date.now();
    const then = new Date(timestamp).getTime();
    const diff = now - then;
    const minutes = Math.floor(diff / 60000);
    const hours = Math.floor(diff / 3600000);
    const days = Math.floor(diff / 86400000);

    if (minutes < 1) return "just now";
    if (minutes < 60) return `${minutes}m ago`;
    if (hours < 24) return `${hours}h ago`;
    return `${days}d ago`;
  };

  const getEventIcon = (type: string) => {
    if (type.includes("question") || type.includes("answered"))
      return <MessageSquare className="w-4 h-4" />;
    if (type.includes("knowledge") || type.includes("created"))
      return <BookOpen className="w-4 h-4" />;
    if (type.includes("teaching") || type.includes("approved"))
      return <CheckCircle className="w-4 h-4 text-green-500" />;
    if (type.includes("escalat"))
      return <XCircle className="w-4 h-4 text-yellow-500" />;
    if (type.includes("channel"))
      return <Hash className="w-4 h-4" />;
    return <Activity className="w-4 h-4" />;
  };

  const getEventLabel = (type: string) => {
    return type
      .replace(/_/g, " ")
      .replace(/\b\w/g, (c) => c.toUpperCase());
  };

  return (
    <div className="p-8 max-w-7xl mx-auto space-y-8">
      <div className="flex items-center justify-between">
        <div className="flex items-center gap-3">
          <div className="w-10 h-10 rounded-xl bg-gradient-to-br from-blue-600 to-indigo-600 flex items-center justify-center">
            <Brain className="w-5 h-5 text-white" />
          </div>
          <div>
            <h1 className="text-2xl font-semibold text-gray-900 dark:text-white">
              Dashboard
            </h1>
            <p className="text-sm text-gray-500">
              Monitor your self-learning agent
            </p>
          </div>
        </div>
        <button
          onClick={fetchData}
          className="flex items-center gap-1.5 px-3 py-2 text-sm font-medium text-gray-700 dark:text-gray-300 bg-white dark:bg-gray-900 border border-gray-200 dark:border-gray-800 rounded-lg hover:bg-gray-50 dark:hover:bg-gray-800"
        >
          <RefreshCw className={`w-4 h-4 ${loading ? "animate-spin" : ""}`} />
          Refresh
        </button>
      </div>

      {/* Stats Cards */}
      <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-4 gap-4">
        <div className="bg-white dark:bg-gray-900 border border-gray-200 dark:border-gray-800 rounded-xl p-5 shadow-sm">
          <div className="flex items-center justify-between">
            <div>
              <div className="text-sm text-gray-500">Active Channels</div>
              <div className="text-3xl font-bold text-gray-900 dark:text-white mt-1">
                {stats?.active_channels ?? 0}
              </div>
              <div className="text-xs text-gray-400 mt-1">
                {stats?.total_channels ?? 0} total configured
              </div>
            </div>
            <Hash className="w-10 h-10 text-blue-500 opacity-80" />
          </div>
        </div>

        <div className="bg-white dark:bg-gray-900 border border-gray-200 dark:border-gray-800 rounded-xl p-5 shadow-sm">
          <div className="flex items-center justify-between">
            <div>
              <div className="text-sm text-gray-500">Knowledge Nodes</div>
              <div className="text-3xl font-bold text-gray-900 dark:text-white mt-1">
                {stats?.total_knowledge_nodes ?? 0}
              </div>
              <div className="text-xs text-gray-400 mt-1">
                Across all channels
              </div>
            </div>
            <BookOpen className="w-10 h-10 text-green-500 opacity-80" />
          </div>
        </div>

        <div className="bg-white dark:bg-gray-900 border border-gray-200 dark:border-gray-800 rounded-xl p-5 shadow-sm">
          <div className="flex items-center justify-between">
            <div>
              <div className="text-sm text-gray-500">Questions Today</div>
              <div className="text-3xl font-bold text-gray-900 dark:text-white mt-1">
                {stats?.questions_answered_today ?? 0}
              </div>
              <div className="text-xs text-gray-400 mt-1">
                {stats?.avg_confidence
                  ? `Avg confidence: ${(stats.avg_confidence * 100).toFixed(0)}%`
                  : "No data yet"}
              </div>
            </div>
            <TrendingUp className="w-10 h-10 text-purple-500 opacity-80" />
          </div>
        </div>

        <div className="bg-white dark:bg-gray-900 border border-gray-200 dark:border-gray-800 rounded-xl p-5 shadow-sm">
          <div className="flex items-center justify-between">
            <div>
              <div className="text-sm text-gray-500">Pending Reviews</div>
              <div className="text-3xl font-bold text-gray-900 dark:text-white mt-1">
                {stats?.teaching_items_pending ?? 0}
              </div>
              <div className="text-xs text-gray-400 mt-1">
                Teaching items to review
              </div>
            </div>
            <ClipboardCheck className="w-10 h-10 text-yellow-500 opacity-80" />
          </div>
        </div>
      </div>

      {/* Main Content */}
      <div className="grid grid-cols-1 lg:grid-cols-3 gap-6">
        {/* Activity Feed */}
        <div className="lg:col-span-2">
          <div className="bg-white dark:bg-gray-900 border border-gray-200 dark:border-gray-800 rounded-xl shadow-sm flex flex-col max-h-[520px]">
            <div className="p-5 border-b border-gray-200 dark:border-gray-800 flex-shrink-0">
              <div className="flex items-center justify-between">
                <h2 className="text-lg font-semibold text-gray-900 dark:text-white">
                  Recent Activity
                </h2>
                <Link
                  href="/analytics"
                  className="text-xs text-blue-600 hover:text-blue-700 dark:text-blue-400"
                >
                  View all
                </Link>
              </div>
            </div>
            <div className="divide-y divide-gray-200 dark:divide-gray-800 overflow-y-auto flex-1">
              {events.length === 0 && (
                <div className="p-8 text-center text-sm text-gray-500">
                  {loading
                    ? "Loading..."
                    : "No recent activity. Start by connecting a Slack channel!"}
                </div>
              )}
              {events.map((event) => (
                <div
                  key={event.id}
                  className="p-4 hover:bg-gray-50 dark:hover:bg-gray-800/50 transition-colors"
                >
                  <div className="flex items-start gap-3">
                    <div className="flex-shrink-0 mt-0.5">
                      <div className="p-2 rounded-lg bg-gray-100 dark:bg-gray-800 text-gray-700 dark:text-gray-300">
                        {getEventIcon(event.event_type)}
                      </div>
                    </div>
                    <div className="flex-1 min-w-0">
                      <p className="text-sm text-gray-900 dark:text-white">
                        {getEventLabel(event.event_type)}
                      </p>
                      {event.channel_id && (
                        <span className="text-xs text-gray-500">
                          #{event.channel_id}
                        </span>
                      )}
                      <div className="text-xs text-gray-400 mt-1">
                        {formatRelativeTime(event.created_at)}
                      </div>
                    </div>
                  </div>
                </div>
              ))}
            </div>
          </div>
        </div>

        {/* Quick Actions */}
        <div className="flex flex-col gap-4">
          <div className="bg-white dark:bg-gray-900 border border-gray-200 dark:border-gray-800 rounded-xl shadow-sm">
            <div className="p-4 border-b border-gray-200 dark:border-gray-800">
              <h2 className="text-lg font-semibold text-gray-900 dark:text-white">
                Quick Actions
              </h2>
            </div>
            <div className="p-4 space-y-2">
              <Link
                href="/chat"
                className="block p-2.5 rounded-lg border border-gray-200 dark:border-gray-800 hover:border-blue-300 dark:hover:border-blue-700 transition-colors group"
              >
                <div className="flex items-center gap-3">
                  <div className="p-1.5 rounded-lg bg-blue-50 dark:bg-blue-900/20 text-blue-600 dark:text-blue-400 group-hover:bg-blue-100 dark:group-hover:bg-blue-900/30 transition-colors">
                    <MessageSquare className="w-4 h-4" />
                  </div>
                  <div>
                    <div className="text-sm font-medium text-gray-900 dark:text-white">
                      Chat with Agent
                    </div>
                    <div className="text-xs text-gray-500">
                      Ask questions about your team
                    </div>
                  </div>
                </div>
              </Link>

              <Link
                href="/knowledge"
                className="block p-2.5 rounded-lg border border-gray-200 dark:border-gray-800 hover:border-green-300 dark:hover:border-green-700 transition-colors group"
              >
                <div className="flex items-center gap-3">
                  <div className="p-1.5 rounded-lg bg-green-50 dark:bg-green-900/20 text-green-600 dark:text-green-400 group-hover:bg-green-100 dark:group-hover:bg-green-900/30 transition-colors">
                    <BookOpen className="w-4 h-4" />
                  </div>
                  <div>
                    <div className="text-sm font-medium text-gray-900 dark:text-white">
                      Browse Knowledge
                    </div>
                    <div className="text-xs text-gray-500">
                      Explore what the agent has learned
                    </div>
                  </div>
                </div>
              </Link>

              <Link
                href="/knowledge/pending"
                className="block p-2.5 rounded-lg border border-gray-200 dark:border-gray-800 hover:border-yellow-300 dark:hover:border-yellow-700 transition-colors group"
              >
                <div className="flex items-center gap-3">
                  <div className="p-1.5 rounded-lg bg-yellow-50 dark:bg-yellow-900/20 text-yellow-600 dark:text-yellow-400 group-hover:bg-yellow-100 dark:group-hover:bg-yellow-900/30 transition-colors">
                    <ClipboardCheck className="w-4 h-4" />
                  </div>
                  <div>
                    <div className="text-sm font-medium text-gray-900 dark:text-white">
                      Review Teaching Items
                    </div>
                    <div className="text-xs text-gray-500">
                      Approve or reject pending knowledge
                    </div>
                  </div>
                </div>
              </Link>

              <Link
                href="/analytics"
                className="block p-2.5 rounded-lg border border-gray-200 dark:border-gray-800 hover:border-purple-300 dark:hover:border-purple-700 transition-colors group"
              >
                <div className="flex items-center gap-3">
                  <div className="p-1.5 rounded-lg bg-purple-50 dark:bg-purple-900/20 text-purple-600 dark:text-purple-400 group-hover:bg-purple-100 dark:group-hover:bg-purple-900/30 transition-colors">
                    <BarChart3 className="w-4 h-4" />
                  </div>
                  <div>
                    <div className="text-sm font-medium text-gray-900 dark:text-white">
                      View Analytics
                    </div>
                    <div className="text-xs text-gray-500">
                      Usage stats and metrics
                    </div>
                  </div>
                </div>
              </Link>
            </div>
          </div>

          {/* System Status */}
          <div className="bg-white dark:bg-gray-900 border border-gray-200 dark:border-gray-800 rounded-xl shadow-sm">
            <div className="p-4 border-b border-gray-200 dark:border-gray-800">
              <h2 className="text-lg font-semibold text-gray-900 dark:text-white">
                System Status
              </h2>
            </div>
            <div className="p-4 space-y-3">
              <ServiceStatus name="Config Service" port={8001} />
              <ServiceStatus name="Learning Engine" port={8002} />
              <ServiceStatus name="Agent Service" port={8003} />
            </div>
          </div>
        </div>
      </div>
    </div>
  );
}

function ServiceStatus({ name, port }: { name: string; port: number }) {
  const [status, setStatus] = useState<"loading" | "up" | "down">("loading");

  useEffect(() => {
    const checkHealth = async () => {
      try {
        const res = await fetch(`/api/v1/health`, {
          signal: AbortSignal.timeout(3000),
        });
        setStatus(res.ok ? "up" : "down");
      } catch {
        setStatus("down");
      }
    };

    checkHealth();
  }, [port]);

  return (
    <div className="flex items-center justify-between">
      <div className="flex items-center gap-2">
        <div
          className={`w-2 h-2 rounded-full ${
            status === "loading"
              ? "bg-gray-300 animate-pulse"
              : status === "up"
                ? "bg-green-500"
                : "bg-red-500"
          }`}
        />
        <span className="text-sm text-gray-700 dark:text-gray-300">
          {name}
        </span>
      </div>
      <span className="text-xs text-gray-400 font-mono">:{port}</span>
    </div>
  );
}
