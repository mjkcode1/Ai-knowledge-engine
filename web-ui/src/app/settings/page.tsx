"use client";

import { useState, useEffect, useCallback } from "react";
import {
  Settings,
  Save,
  Key,
  Hash,
  Bell,
  Sliders,
  Clock,
  RefreshCw,
  Copy,
  Check,
  Plus,
  Trash2,
} from "lucide-react";
import { clsx } from "clsx";

interface ChannelConfig {
  id: string;
  channel_id: string;
  channel_name?: string;
  use_case: string;
  buddy_channel_id?: string;
  confidence_threshold: number;
  max_escalations_per_hour: number;
  quiet_hours_start?: string;
  quiet_hours_end?: string;
  is_active: boolean;
}

interface TeamToken {
  id: string;
  name: string;
  token_prefix: string;
  created_at: string;
  last_used_at?: string;
}

export default function SettingsPage() {
  const [activeTab, setActiveTab] = useState<
    "channels" | "tokens" | "general"
  >("channels");
  const [channels, setChannels] = useState<ChannelConfig[]>([]);
  const [tokens, setTokens] = useState<TeamToken[]>([]);
  const [loading, setLoading] = useState(true);
  const [copiedToken, setCopiedToken] = useState<string | null>(null);

  const fetchData = useCallback(async () => {
    setLoading(true);
    try {
      const [channelsRes, tokensRes] = await Promise.allSettled([
        fetch("/api/v1/channels/default").then((r) =>
          r.ok ? r.json() : null
        ),
        fetch("/api/v1/tokens/default").then((r) =>
          r.ok ? r.json() : null
        ),
      ]);

      if (channelsRes.status === "fulfilled" && channelsRes.value) {
        const result = channelsRes.value.result || channelsRes.value;
        setChannels(result.channels || result.items || []);
      }
      if (tokensRes.status === "fulfilled" && tokensRes.value) {
        const result = tokensRes.value.result || tokensRes.value;
        setTokens(result.tokens || result.items || []);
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

  const copyToClipboard = (text: string, id: string) => {
    navigator.clipboard.writeText(text);
    setCopiedToken(id);
    setTimeout(() => setCopiedToken(null), 2000);
  };

  const tabs = [
    { id: "channels" as const, label: "Channels", icon: Hash },
    { id: "tokens" as const, label: "API Tokens", icon: Key },
    { id: "general" as const, label: "General", icon: Sliders },
  ];

  return (
    <div className="p-8 max-w-5xl mx-auto space-y-6">
      <div className="flex items-center gap-3">
        <Settings className="w-6 h-6 text-gray-600 dark:text-gray-400" />
        <div>
          <h1 className="text-lg font-semibold text-gray-900 dark:text-white">
            Settings
          </h1>
          <p className="text-xs text-gray-500">
            Configure channels, tokens, and preferences
          </p>
        </div>
      </div>

      {/* Tabs */}
      <div className="flex border-b border-gray-200 dark:border-gray-800">
        {tabs.map((tab) => (
          <button
            key={tab.id}
            onClick={() => setActiveTab(tab.id)}
            className={clsx(
              "flex items-center gap-2 px-4 py-3 text-sm font-medium transition-colors border-b-2",
              activeTab === tab.id
                ? "text-blue-600 border-blue-600 bg-blue-50/50 dark:bg-blue-900/10 dark:text-blue-400 dark:border-blue-400"
                : "text-gray-500 border-transparent hover:text-gray-700 dark:hover:text-gray-300"
            )}
          >
            <tab.icon className="w-4 h-4" />
            {tab.label}
          </button>
        ))}
      </div>

      {/* Channels Tab */}
      {activeTab === "channels" && (
        <div className="space-y-4">
          {loading ? (
            <div className="p-12 text-center text-sm text-gray-500">
              Loading channels...
            </div>
          ) : channels.length === 0 ? (
            <div className="bg-white dark:bg-gray-900 border border-gray-200 dark:border-gray-800 rounded-xl p-12 text-center">
              <Hash className="w-12 h-12 text-gray-300 dark:text-gray-700 mx-auto mb-3" />
              <h3 className="text-sm font-medium text-gray-900 dark:text-white mb-1">
                No channels configured
              </h3>
              <p className="text-xs text-gray-500">
                Add the bot to a Slack channel to get started.
              </p>
            </div>
          ) : (
            channels.map((channel) => (
              <div
                key={channel.id}
                className="bg-white dark:bg-gray-900 border border-gray-200 dark:border-gray-800 rounded-xl p-5 shadow-sm"
              >
                <div className="flex items-center justify-between mb-4">
                  <div className="flex items-center gap-3">
                    <Hash className="w-5 h-5 text-gray-400" />
                    <div>
                      <h3 className="text-sm font-semibold text-gray-900 dark:text-white">
                        {channel.channel_name || channel.channel_id}
                      </h3>
                      <span className="text-xs text-gray-500">
                        Use case: {channel.use_case}
                      </span>
                    </div>
                  </div>
                  <div
                    className={clsx(
                      "px-2 py-1 rounded-full text-xs font-medium",
                      channel.is_active
                        ? "bg-green-100 text-green-700 dark:bg-green-900/30 dark:text-green-400"
                        : "bg-gray-100 text-gray-500 dark:bg-gray-800 dark:text-gray-500"
                    )}
                  >
                    {channel.is_active ? "Active" : "Inactive"}
                  </div>
                </div>

                <div className="grid grid-cols-2 md:grid-cols-4 gap-4 text-sm">
                  <div>
                    <div className="text-xs text-gray-500 mb-1">
                      Confidence Threshold
                    </div>
                    <div className="font-medium text-gray-900 dark:text-white">
                      {(channel.confidence_threshold * 100).toFixed(0)}%
                    </div>
                  </div>
                  <div>
                    <div className="text-xs text-gray-500 mb-1">
                      Max Escalations/hr
                    </div>
                    <div className="font-medium text-gray-900 dark:text-white">
                      {channel.max_escalations_per_hour}
                    </div>
                  </div>
                  <div>
                    <div className="text-xs text-gray-500 mb-1">
                      Buddy Channel
                    </div>
                    <div className="font-medium text-gray-900 dark:text-white">
                      {channel.buddy_channel_id || "—"}
                    </div>
                  </div>
                  <div>
                    <div className="text-xs text-gray-500 mb-1">
                      Quiet Hours
                    </div>
                    <div className="font-medium text-gray-900 dark:text-white">
                      {channel.quiet_hours_start && channel.quiet_hours_end
                        ? `${channel.quiet_hours_start}–${channel.quiet_hours_end}`
                        : "None"}
                    </div>
                  </div>
                </div>
              </div>
            ))
          )}
        </div>
      )}

      {/* Tokens Tab */}
      {activeTab === "tokens" && (
        <div className="space-y-4">
          <div className="flex justify-end">
            <button className="flex items-center gap-1.5 px-3 py-2 text-sm font-medium bg-blue-600 text-white rounded-lg hover:bg-blue-700">
              <Plus className="w-4 h-4" />
              Generate Token
            </button>
          </div>

          {loading ? (
            <div className="p-12 text-center text-sm text-gray-500">
              Loading tokens...
            </div>
          ) : tokens.length === 0 ? (
            <div className="bg-white dark:bg-gray-900 border border-gray-200 dark:border-gray-800 rounded-xl p-12 text-center">
              <Key className="w-12 h-12 text-gray-300 dark:text-gray-700 mx-auto mb-3" />
              <h3 className="text-sm font-medium text-gray-900 dark:text-white mb-1">
                No API tokens
              </h3>
              <p className="text-xs text-gray-500">
                Generate a token to access the API.
              </p>
            </div>
          ) : (
            <div className="bg-white dark:bg-gray-900 border border-gray-200 dark:border-gray-800 rounded-xl overflow-hidden">
              <table className="w-full">
                <thead>
                  <tr className="border-b border-gray-200 dark:border-gray-800">
                    <th className="text-left text-xs font-medium text-gray-500 uppercase tracking-wide px-4 py-3">
                      Name
                    </th>
                    <th className="text-left text-xs font-medium text-gray-500 uppercase tracking-wide px-4 py-3">
                      Prefix
                    </th>
                    <th className="text-left text-xs font-medium text-gray-500 uppercase tracking-wide px-4 py-3">
                      Created
                    </th>
                    <th className="text-left text-xs font-medium text-gray-500 uppercase tracking-wide px-4 py-3">
                      Last Used
                    </th>
                    <th className="text-right text-xs font-medium text-gray-500 uppercase tracking-wide px-4 py-3">
                      Actions
                    </th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-gray-200 dark:divide-gray-800">
                  {tokens.map((token) => (
                    <tr key={token.id}>
                      <td className="px-4 py-3 text-sm text-gray-900 dark:text-white font-medium">
                        {token.name}
                      </td>
                      <td className="px-4 py-3 text-sm font-mono text-gray-500">
                        {token.token_prefix}...
                      </td>
                      <td className="px-4 py-3 text-sm text-gray-500">
                        {new Date(
                          token.created_at
                        ).toLocaleDateString()}
                      </td>
                      <td className="px-4 py-3 text-sm text-gray-500">
                        {token.last_used_at
                          ? new Date(
                              token.last_used_at
                            ).toLocaleDateString()
                          : "Never"}
                      </td>
                      <td className="px-4 py-3 text-right">
                        <button
                          onClick={() =>
                            copyToClipboard(
                              token.token_prefix,
                              token.id
                            )
                          }
                          className="p-1.5 text-gray-400 hover:text-gray-600 dark:hover:text-gray-300"
                          title="Copy prefix"
                        >
                          {copiedToken === token.id ? (
                            <Check className="w-4 h-4 text-green-500" />
                          ) : (
                            <Copy className="w-4 h-4" />
                          )}
                        </button>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </div>
      )}

      {/* General Tab */}
      {activeTab === "general" && (
        <div className="bg-white dark:bg-gray-900 border border-gray-200 dark:border-gray-800 rounded-xl p-6 space-y-6">
          <div>
            <h3 className="text-sm font-semibold text-gray-900 dark:text-white mb-4">
              Default Settings
            </h3>
            <div className="space-y-4">
              <div>
                <label className="block text-sm font-medium text-gray-700 dark:text-gray-300 mb-1">
                  Default Use Case
                </label>
                <select className="w-full max-w-xs text-sm border border-gray-200 dark:border-gray-700 bg-gray-50 dark:bg-gray-800 rounded-lg px-3 py-2 focus:outline-none focus:ring-2 focus:ring-blue-500">
                  <option value="helpdesk">Helpdesk</option>
                  <option value="engineering">Engineering</option>
                  <option value="engineering_onboarding">Onboarding</option>
                  <option value="chief_of_staff">Chief of Staff</option>
                  <option value="custom">Custom</option>
                </select>
              </div>

              <div>
                <label className="block text-sm font-medium text-gray-700 dark:text-gray-300 mb-1">
                  Confidence Threshold for Escalation
                </label>
                <input
                  type="number"
                  min="0"
                  max="1"
                  step="0.1"
                  defaultValue="0.3"
                  className="w-full max-w-xs text-sm border border-gray-200 dark:border-gray-700 bg-gray-50 dark:bg-gray-800 rounded-lg px-3 py-2 focus:outline-none focus:ring-2 focus:ring-blue-500"
                />
                <p className="text-xs text-gray-500 mt-1">
                  Questions with confidence below this threshold will be
                  escalated to buddies.
                </p>
              </div>

              <div>
                <label className="block text-sm font-medium text-gray-700 dark:text-gray-300 mb-1">
                  Daily Learning Schedule
                </label>
                <div className="flex items-center gap-2">
                  <Clock className="w-4 h-4 text-gray-400" />
                  <input
                    type="time"
                    defaultValue="02:00"
                    className="text-sm border border-gray-200 dark:border-gray-700 bg-gray-50 dark:bg-gray-800 rounded-lg px-3 py-2 focus:outline-none focus:ring-2 focus:ring-blue-500"
                  />
                  <span className="text-xs text-gray-500">
                    Team timezone
                  </span>
                </div>
              </div>
            </div>
          </div>

          <div className="pt-4 border-t border-gray-200 dark:border-gray-800">
            <button className="flex items-center gap-2 px-4 py-2 text-sm font-medium bg-blue-600 text-white rounded-lg hover:bg-blue-700">
              <Save className="w-4 h-4" />
              Save Changes
            </button>
          </div>
        </div>
      )}
    </div>
  );
}
