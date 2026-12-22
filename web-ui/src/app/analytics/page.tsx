"use client";

import { useState, useEffect, useCallback } from "react";
import {
  BarChart3,
  TrendingUp,
  MessageSquare,
  BookOpen,
  Brain,
  Users,
  RefreshCw,
  ArrowUpRight,
  ArrowDownRight,
  Calendar,
} from "lucide-react";
import { clsx } from "clsx";

interface AnalyticsData {
  daily_active_channels: number;
  questions_answered: number;
  questions_high_confidence: number;
  knowledge_nodes_created: number;
  corrections_received: number;
  corrections_learned: number;
  buddy_escalations: number;
  buddy_responses: number;
  teaching_approved: number;
  teaching_rejected: number;
  avg_confidence: number;
}

interface EventCount {
  event_type: string;
  count: number;
}

export default function AnalyticsPage() {
  const [data, setData] = useState<AnalyticsData | null>(null);
  const [eventCounts, setEventCounts] = useState<EventCount[]>([]);
  const [period, setPeriod] = useState<"7d" | "30d" | "90d">("7d");
  const [loading, setLoading] = useState(true);

  const fetchAnalytics = useCallback(async () => {
    setLoading(true);
    try {
      const [statsRes, countsRes] = await Promise.allSettled([
        fetch(`/api/v1/analytics/summary?period=${period}`).then((r) =>
          r.ok ? r.json() : null
        ),
        fetch(`/api/v1/analytics/events/counts?period=${period}`).then(
          (r) => (r.ok ? r.json() : null)
        ),
      ]);

      if (statsRes.status === "fulfilled" && statsRes.value) {
        setData(statsRes.value.result || statsRes.value);
      }
      if (countsRes.status === "fulfilled" && countsRes.value) {
        const result = countsRes.value.result || countsRes.value;
        setEventCounts(result.counts || result || []);
      }
    } catch {
      // services may not be running
    } finally {
      setLoading(false);
    }
  }, [period]);

  useEffect(() => {
    fetchAnalytics();
  }, [fetchAnalytics]);

  const periodLabel = period === "7d" ? "7 days" : period === "30d" ? "30 days" : "90 days";

  const stats = [
    {
      label: "Questions Answered",
      value: data?.questions_answered ?? 0,
      subValue: data?.questions_high_confidence
        ? `${data.questions_high_confidence} high confidence`
        : undefined,
      icon: MessageSquare,
      color: "text-blue-600 dark:text-blue-400",
      bgColor: "bg-blue-50 dark:bg-blue-900/20",
    },
    {
      label: "Knowledge Nodes Created",
      value: data?.knowledge_nodes_created ?? 0,
      icon: BookOpen,
      color: "text-green-600 dark:text-green-400",
      bgColor: "bg-green-50 dark:bg-green-900/20",
    },
    {
      label: "Avg Confidence",
      value: data?.avg_confidence
        ? `${(data.avg_confidence * 100).toFixed(0)}%`
        : "N/A",
      icon: Brain,
      color: "text-purple-600 dark:text-purple-400",
      bgColor: "bg-purple-50 dark:bg-purple-900/20",
    },
    {
      label: "Active Channels",
      value: data?.daily_active_channels ?? 0,
      icon: TrendingUp,
      color: "text-indigo-600 dark:text-indigo-400",
      bgColor: "bg-indigo-50 dark:bg-indigo-900/20",
    },
    {
      label: "Corrections Learned",
      value: data?.corrections_learned ?? 0,
      subValue: data?.corrections_received
        ? `${data.corrections_received} received`
        : undefined,
      icon: ArrowUpRight,
      color: "text-teal-600 dark:text-teal-400",
      bgColor: "bg-teal-50 dark:bg-teal-900/20",
    },
    {
      label: "Buddy Escalations",
      value: data?.buddy_escalations ?? 0,
      subValue: data?.buddy_responses
        ? `${data.buddy_responses} responses`
        : undefined,
      icon: Users,
      color: "text-orange-600 dark:text-orange-400",
      bgColor: "bg-orange-50 dark:bg-orange-900/20",
    },
  ];

  return (
    <div className="p-8 max-w-7xl mx-auto space-y-8">
      <div className="flex items-center justify-between">
        <div className="flex items-center gap-3">
          <BarChart3 className="w-6 h-6 text-purple-600" />
          <div>
            <h1 className="text-lg font-semibold text-gray-900 dark:text-white">
              Analytics
            </h1>
            <p className="text-xs text-gray-500">
              Usage statistics and learning metrics
            </p>
          </div>
        </div>
        <div className="flex items-center gap-3">
          <div className="flex border border-gray-200 dark:border-gray-700 rounded-lg overflow-hidden">
            {(["7d", "30d", "90d"] as const).map((p) => (
              <button
                key={p}
                onClick={() => setPeriod(p)}
                className={clsx(
                  "px-3 py-1.5 text-sm font-medium transition-colors",
                  period === p
                    ? "bg-blue-600 text-white"
                    : "text-gray-600 dark:text-gray-400 hover:bg-gray-50 dark:hover:bg-gray-800"
                )}
              >
                {p}
              </button>
            ))}
          </div>
          <button
            onClick={fetchAnalytics}
            className="flex items-center gap-1.5 px-3 py-1.5 text-sm text-gray-600 dark:text-gray-400 border border-gray-200 dark:border-gray-700 rounded-lg hover:bg-gray-50 dark:hover:bg-gray-800"
          >
            <RefreshCw
              className={`w-3.5 h-3.5 ${loading ? "animate-spin" : ""}`}
            />
            Refresh
          </button>
        </div>
      </div>

      {/* North Star Metrics */}
      <div>
        <h2 className="text-sm font-medium text-gray-500 uppercase tracking-wide mb-4">
          Last {periodLabel}
        </h2>
        <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-3 gap-4">
          {stats.map((stat) => (
            <div
              key={stat.label}
              className="bg-white dark:bg-gray-900 border border-gray-200 dark:border-gray-800 rounded-xl p-5 shadow-sm"
            >
              <div className="flex items-start justify-between">
                <div>
                  <div className="text-sm text-gray-500">{stat.label}</div>
                  <div className="text-3xl font-bold text-gray-900 dark:text-white mt-1">
                    {stat.value}
                  </div>
                  {stat.subValue && (
                    <div className="text-xs text-gray-400 mt-1">
                      {stat.subValue}
                    </div>
                  )}
                </div>
                <div className={`p-2 rounded-lg ${stat.bgColor}`}>
                  <stat.icon className={`w-5 h-5 ${stat.color}`} />
                </div>
              </div>
            </div>
          ))}
        </div>
      </div>

      {/* Teaching Stats */}
      <div className="grid grid-cols-1 lg:grid-cols-2 gap-6">
        <div className="bg-white dark:bg-gray-900 border border-gray-200 dark:border-gray-800 rounded-xl shadow-sm">
          <div className="p-5 border-b border-gray-200 dark:border-gray-800">
            <h2 className="text-lg font-semibold text-gray-900 dark:text-white">
              Teaching Review
            </h2>
          </div>
          <div className="p-5 space-y-4">
            <div className="flex items-center justify-between">
              <span className="text-sm text-gray-600 dark:text-gray-400">
                Approved
              </span>
              <span className="text-sm font-bold text-green-600 dark:text-green-400">
                {data?.teaching_approved ?? 0}
              </span>
            </div>
            <div className="flex items-center justify-between">
              <span className="text-sm text-gray-600 dark:text-gray-400">
                Rejected
              </span>
              <span className="text-sm font-bold text-red-600 dark:text-red-400">
                {data?.teaching_rejected ?? 0}
              </span>
            </div>
            {data &&
              (data.teaching_approved + data.teaching_rejected > 0) && (
                <div>
                  <div className="text-xs text-gray-500 mb-1">
                    Approval Rate
                  </div>
                  <div className="w-full bg-gray-200 dark:bg-gray-800 rounded-full h-2">
                    <div
                      className="bg-green-500 h-2 rounded-full transition-all"
                      style={{
                        width: `${(data.teaching_approved / (data.teaching_approved + data.teaching_rejected)) * 100}%`,
                      }}
                    />
                  </div>
                  <div className="text-xs text-gray-400 mt-1">
                    {(
                      (data.teaching_approved /
                        (data.teaching_approved + data.teaching_rejected)) *
                      100
                    ).toFixed(0)}
                    % approved
                  </div>
                </div>
              )}
          </div>
        </div>

        {/* Event Breakdown */}
        <div className="bg-white dark:bg-gray-900 border border-gray-200 dark:border-gray-800 rounded-xl shadow-sm">
          <div className="p-5 border-b border-gray-200 dark:border-gray-800">
            <h2 className="text-lg font-semibold text-gray-900 dark:text-white">
              Event Breakdown
            </h2>
          </div>
          <div className="p-5">
            {eventCounts.length === 0 ? (
              <div className="text-center text-sm text-gray-500 py-8">
                No event data available
              </div>
            ) : (
              <div className="space-y-3">
                {eventCounts.slice(0, 8).map((ec) => (
                  <div
                    key={ec.event_type}
                    className="flex items-center justify-between"
                  >
                    <span className="text-sm text-gray-600 dark:text-gray-400">
                      {ec.event_type
                        .replace(/_/g, " ")
                        .replace(/\b\w/g, (c) => c.toUpperCase())}
                    </span>
                    <span className="text-sm font-bold text-gray-900 dark:text-white">
                      {ec.count}
                    </span>
                  </div>
                ))}
              </div>
            )}
          </div>
        </div>
      </div>
    </div>
  );
}
