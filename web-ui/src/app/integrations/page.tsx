"use client";

import { useState, useEffect, useCallback } from "react";
import {
  Plug,
  Plus,
  Trash2,
  RefreshCw,
  CheckCircle2,
  XCircle,
  AlertCircle,
  Clock,
  ExternalLink,
  Loader2,
  ChevronDown,
  X,
} from "lucide-react";
import { clsx } from "clsx";

interface Integration {
  id: string;
  type: string;
  config: Record<string, string>;
  status: string;
  last_synced_at: string | null;
  error_message: string | null;
  error_at: string | null;
  sync_frequency_seconds: number;
  created_at: string | null;
}

const INTEGRATION_DEFS: Record<
  string,
  {
    label: string;
    description: string;
    icon: string;
    color: string;
    fields: { key: string; label: string; placeholder: string; sensitive?: boolean }[];
    instructions?: string;
    managed?: boolean;
  }
> = {
  slack: {
    label: "Slack",
    description: "Real-time messages, channel history, and thread scanning",
    icon: "💬",
    color: "bg-purple-600",
    fields: [],
    managed: true,
  },
  notion: {
    label: "Notion",
    description: "Sync pages, wikis, and databases from Notion",
    icon: "📝",
    color: "bg-gray-900 dark:bg-white",
    fields: [
      {
        key: "api_key",
        label: "Integration Token",
        placeholder: "secret_...",
        sensitive: true,
      },
    ],
    instructions:
      "1. Go to notion.so/profile/integrations\n2. Click 'New integration' and create one\n3. Copy the 'Internal Integration Secret'\n4. In Notion, share your top-level pages with the integration\n   (click ··· → Add connections → select your integration)",
  },
  github: {
    label: "GitHub",
    description: "Index repositories, docs, and merged pull requests",
    icon: "🐙",
    color: "bg-gray-800",
    fields: [
      { key: "repo", label: "Repository", placeholder: "owner/repo-name" },
      {
        key: "token",
        label: "Personal Access Token (optional for public repos)",
        placeholder: "ghp_...",
        sensitive: true,
      },
    ],
  },
  confluence: {
    label: "Confluence",
    description: "Sync pages and documentation from Confluence",
    icon: "📘",
    color: "bg-blue-700",
    fields: [
      { key: "url", label: "Confluence URL", placeholder: "https://your-company.atlassian.net" },
      { key: "email", label: "Email", placeholder: "you@company.com" },
      { key: "api_token", label: "API Token", placeholder: "ATATT3...", sensitive: true },
    ],
  },
  jira: {
    label: "Jira",
    description: "Sync issues, tickets, and project updates",
    icon: "🎫",
    color: "bg-blue-600",
    fields: [
      { key: "url", label: "Jira URL", placeholder: "https://your-company.atlassian.net" },
      { key: "email", label: "Email", placeholder: "you@company.com" },
      { key: "api_token", label: "API Token", placeholder: "ATATT3...", sensitive: true },
    ],
  },
  linear: {
    label: "Linear",
    description: "Sync issues and project tracking from Linear",
    icon: "📐",
    color: "bg-indigo-600",
    fields: [
      { key: "api_key", label: "API Key", placeholder: "lin_api_...", sensitive: true },
    ],
  },
  aws: {
    label: "AWS",
    description: "CloudWatch alarms, EKS clusters, S3 runbooks",
    icon: "☁️",
    color: "bg-orange-500",
    fields: [
      { key: "aws_access_key_id", label: "Access Key ID", placeholder: "AKIA..." },
      { key: "aws_secret_access_key", label: "Secret Access Key", placeholder: "wJa...", sensitive: true },
      { key: "region", label: "Region", placeholder: "us-west-2" },
      { key: "eks_cluster", label: "EKS Cluster Name (optional)", placeholder: "my-cluster" },
      { key: "s3_bucket", label: "S3 Docs Bucket (optional)", placeholder: "my-runbooks" },
    ],
    instructions:
      "Create an IAM user with read-only access:\n• CloudWatchReadOnlyAccess\n• AmazonEKSClusterPolicy (or eks:DescribeCluster)\n• AmazonS3ReadOnlyAccess (for docs bucket)\n\nGenerate an access key for the user.",
  },
  google_drive: {
    label: "Google Drive",
    description: "Sync Google Docs, Sheets, and Slides from your Drive",
    icon: "📄",
    color: "bg-green-600",
    fields: [
      {
        key: "access_token",
        label: "Access Token (or use OAuth below)",
        placeholder: "ya29.a0...",
        sensitive: true,
      },
    ],
  },
  circleback: {
    label: "Circleback",
    description: "Meeting notes, action items, and transcripts via webhook",
    icon: "🎙️",
    color: "bg-teal-600",
    fields: [],
    instructions:
      "1. Open Circleback → Automations → Create automation\n2. Add a Webhook step\n3. Set endpoint URL to: YOUR_DOMAIN/api/v1/webhook/circleback\n4. Enable: Notes, Action Items, Transcript, Attendees\n5. Save the automation",
    managed: true,
  },
};

interface OAuthProviders {
  [key: string]: { configured: boolean; start_url: string };
}

export default function IntegrationsPage() {
  const [integrations, setIntegrations] = useState<Integration[]>([]);
  const [loading, setLoading] = useState(true);
  const [showAdd, setShowAdd] = useState(false);
  const [addType, setAddType] = useState("");
  const [addConfig, setAddConfig] = useState<Record<string, string>>({});
  const [validating, setValidating] = useState(false);
  const [validationError, setValidationError] = useState("");
  const [saving, setSaving] = useState(false);
  const [syncing, setSyncing] = useState<string | null>(null);
  const [oauthProviders, setOauthProviders] = useState<OAuthProviders>({});
  const [useManualEntry, setUseManualEntry] = useState(false);
  const [successMessage, setSuccessMessage] = useState("");

  const fetchIntegrations = useCallback(async () => {
    try {
      const [intRes, oauthRes] = await Promise.allSettled([
        fetch("/api/v1/integrations").then((r) => r.ok ? r.json() : null),
        fetch("/api/v1/oauth/providers").then((r) => r.ok ? r.json() : null),
      ]);

      if (intRes.status === "fulfilled" && intRes.value) {
        setIntegrations(intRes.value.result || []);
      }
      if (oauthRes.status === "fulfilled" && oauthRes.value) {
        setOauthProviders(oauthRes.value.result || {});
      }
    } catch {
      // service may not be running
    } finally {
      setLoading(false);
    }

    const params = new URLSearchParams(window.location.search);
    const connected = params.get("connected");
    if (connected) {
      setSuccessMessage(`${connected.charAt(0).toUpperCase() + connected.slice(1)} connected successfully!`);
      window.history.replaceState({}, "", "/integrations");
      setTimeout(() => setSuccessMessage(""), 5000);
    }
    const error = params.get("error");
    if (error) {
      setValidationError(params.get("detail") || error);
      window.history.replaceState({}, "", "/integrations");
    }
  }, []);

  useEffect(() => {
    fetchIntegrations();
  }, [fetchIntegrations]);

  const handleValidateAndSave = async () => {
    if (!addType) return;
    const def = INTEGRATION_DEFS[addType];
    if (!def) return;

    const required = def.fields.filter((f) => !f.label.includes("optional"));
    for (const field of required) {
      if (!addConfig[field.key]?.trim()) {
        setValidationError(`${field.label} is required`);
        return;
      }
    }

    setValidating(true);
    setValidationError("");

    try {
      const valRes = await fetch("/api/v1/integrations", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ _action: "validate", type: addType, config: addConfig }),
      });
      const valData = await valRes.json();
      if (!valData.success) {
        setValidationError(valData.error || "Validation failed");
        setValidating(false);
        return;
      }
    } catch {
      setValidationError("Could not reach validation service");
      setValidating(false);
      return;
    }

    setValidating(false);
    setSaving(true);

    try {
      const res = await fetch("/api/v1/integrations", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ type: addType, config: addConfig }),
      });
      const data = await res.json();
      if (data.success) {
        setShowAdd(false);
        setAddType("");
        setAddConfig({});
        await fetchIntegrations();
      } else {
        setValidationError(data.error || "Failed to save");
      }
    } catch {
      setValidationError("Failed to save integration");
    } finally {
      setSaving(false);
    }
  };

  const handleDisconnect = async (id: string) => {
    if (!confirm("Disconnect this integration? It will stop syncing.")) return;
    try {
      await fetch(`/api/v1/integrations?id=${id}`, { method: "DELETE" });
      await fetchIntegrations();
    } catch {
      // ignore
    }
  };

  const handleSync = async (type: string) => {
    setSyncing(type);
    try {
      await fetch("/api/v1/integrations", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ _action: "sync", type }),
      });
      await fetchIntegrations();
    } catch {
      // ignore
    } finally {
      setSyncing(null);
    }
  };

  const connectedTypes = new Set(
    integrations.filter((i) => i.status !== "disconnected").map((i) => i.type)
  );
  const availableTypes = Object.keys(INTEGRATION_DEFS).filter(
    (t) => !connectedTypes.has(t)
  );

  const statusIcon = (status: string) => {
    switch (status) {
      case "active":
        return <CheckCircle2 className="w-4 h-4 text-green-500" />;
      case "error":
        return <XCircle className="w-4 h-4 text-red-500" />;
      default:
        return <AlertCircle className="w-4 h-4 text-gray-400" />;
    }
  };

  const statusBadge = (status: string) => {
    const styles: Record<string, string> = {
      active: "bg-green-100 text-green-700 dark:bg-green-900/30 dark:text-green-400",
      error: "bg-red-100 text-red-700 dark:bg-red-900/30 dark:text-red-400",
      disconnected: "bg-gray-100 text-gray-500 dark:bg-gray-800 dark:text-gray-500",
    };
    return (
      <span className={clsx("px-2 py-0.5 rounded-full text-xs font-medium", styles[status] || styles.disconnected)}>
        {status}
      </span>
    );
  };

  const timeAgo = (iso: string | null) => {
    if (!iso) return "Never";
    const diff = Date.now() - new Date(iso).getTime();
    const mins = Math.floor(diff / 60000);
    if (mins < 1) return "Just now";
    if (mins < 60) return `${mins}m ago`;
    const hrs = Math.floor(mins / 60);
    if (hrs < 24) return `${hrs}h ago`;
    const days = Math.floor(hrs / 24);
    return `${days}d ago`;
  };

  return (
    <div className="p-8 max-w-5xl mx-auto space-y-6">
      <div className="flex items-center justify-between">
        <div className="flex items-center gap-3">
          <Plug className="w-6 h-6 text-gray-600 dark:text-gray-400" />
          <div>
            <h1 className="text-lg font-semibold text-gray-900 dark:text-white">
              Integrations
            </h1>
            <p className="text-xs text-gray-500">
              Connect data sources to automatically learn from your tools
            </p>
          </div>
        </div>
        {availableTypes.length > 0 && (
          <button
            onClick={() => {
              setShowAdd(true);
              setAddType("");
              setAddConfig({});
              setValidationError("");
            }}
            className="flex items-center gap-1.5 px-3 py-2 text-sm font-medium bg-blue-600 text-white rounded-lg hover:bg-blue-700"
          >
            <Plus className="w-4 h-4" />
            Connect
          </button>
        )}
      </div>

      {/* Success banner */}
      {successMessage && (
        <div className="flex items-center gap-2 p-3 bg-green-50 dark:bg-green-900/20 border border-green-200 dark:border-green-800 rounded-lg">
          <CheckCircle2 className="w-4 h-4 text-green-600 dark:text-green-400" />
          <span className="text-sm text-green-800 dark:text-green-300">{successMessage}</span>
        </div>
      )}

      {/* Connected integrations */}
      {loading ? (
        <div className="p-12 text-center text-sm text-gray-500">Loading integrations...</div>
      ) : integrations.filter((i) => i.status !== "disconnected").length === 0 ? (
        <div className="bg-white dark:bg-gray-900 border border-gray-200 dark:border-gray-800 rounded-xl p-12 text-center">
          <Plug className="w-12 h-12 text-gray-300 dark:text-gray-700 mx-auto mb-3" />
          <h3 className="text-sm font-medium text-gray-900 dark:text-white mb-1">
            No integrations connected
          </h3>
          <p className="text-xs text-gray-500 mb-4">
            Connect Notion, GitHub, or other tools to start learning from your data.
          </p>
          <button
            onClick={() => {
              setShowAdd(true);
              setAddType("");
              setAddConfig({});
              setValidationError("");
            }}
            className="inline-flex items-center gap-1.5 px-3 py-2 text-sm font-medium bg-blue-600 text-white rounded-lg hover:bg-blue-700"
          >
            <Plus className="w-4 h-4" />
            Connect your first integration
          </button>
        </div>
      ) : (
        <div className="space-y-3">
          {integrations
            .filter((i) => i.status !== "disconnected")
            .map((integration) => {
              const def = INTEGRATION_DEFS[integration.type];
              return (
                <div
                  key={integration.id}
                  className="bg-white dark:bg-gray-900 border border-gray-200 dark:border-gray-800 rounded-xl p-5 shadow-sm"
                >
                  <div className="flex items-center justify-between">
                    <div className="flex items-center gap-3">
                      <span className="text-2xl">{def?.icon || "🔗"}</span>
                      <div>
                        <div className="flex items-center gap-2">
                          <h3 className="text-sm font-semibold text-gray-900 dark:text-white">
                            {def?.label || integration.type}
                          </h3>
                          {statusBadge(integration.status)}
                        </div>
                        <p className="text-xs text-gray-500 mt-0.5">
                          {def?.description || ""}
                        </p>
                      </div>
                    </div>
                    <div className="flex items-center gap-2">
                      <button
                        onClick={() => handleSync(integration.type)}
                        disabled={syncing === integration.type}
                        className="flex items-center gap-1 px-2.5 py-1.5 text-xs font-medium text-gray-600 dark:text-gray-400 border border-gray-200 dark:border-gray-700 rounded-lg hover:bg-gray-50 dark:hover:bg-gray-800 disabled:opacity-50"
                        title="Sync now"
                      >
                        {syncing === integration.type ? (
                          <Loader2 className="w-3.5 h-3.5 animate-spin" />
                        ) : (
                          <RefreshCw className="w-3.5 h-3.5" />
                        )}
                        Sync
                      </button>
                      <button
                        onClick={() => handleDisconnect(integration.id)}
                        className="p-1.5 text-gray-400 hover:text-red-500 dark:hover:text-red-400"
                        title="Disconnect"
                      >
                        <Trash2 className="w-4 h-4" />
                      </button>
                    </div>
                  </div>

                  <div className="mt-3 pt-3 border-t border-gray-100 dark:border-gray-800 grid grid-cols-2 md:grid-cols-4 gap-4 text-xs">
                    <div>
                      <div className="text-gray-500 mb-0.5">Last Synced</div>
                      <div className="font-medium text-gray-900 dark:text-white flex items-center gap-1">
                        <Clock className="w-3 h-3 text-gray-400" />
                        {timeAgo(integration.last_synced_at)}
                      </div>
                    </div>
                    <div>
                      <div className="text-gray-500 mb-0.5">Sync Frequency</div>
                      <div className="font-medium text-gray-900 dark:text-white">
                        Every {integration.sync_frequency_seconds / 3600}h
                      </div>
                    </div>
                    <div>
                      <div className="text-gray-500 mb-0.5">Connected</div>
                      <div className="font-medium text-gray-900 dark:text-white">
                        {integration.created_at
                          ? new Date(integration.created_at).toLocaleDateString()
                          : "—"}
                      </div>
                    </div>
                    <div>
                      <div className="text-gray-500 mb-0.5">Status</div>
                      <div className="flex items-center gap-1">
                        {statusIcon(integration.status)}
                        <span className="font-medium text-gray-900 dark:text-white capitalize">
                          {integration.status}
                        </span>
                      </div>
                    </div>
                  </div>

                  {integration.error_message && (
                    <div className="mt-3 p-2.5 bg-red-50 dark:bg-red-900/20 border border-red-200 dark:border-red-800 rounded-lg">
                      <div className="flex items-start gap-2">
                        <XCircle className="w-4 h-4 text-red-500 mt-0.5 shrink-0" />
                        <div>
                          <div className="text-xs font-medium text-red-800 dark:text-red-300">
                            Sync Error
                          </div>
                          <div className="text-xs text-red-600 dark:text-red-400 mt-0.5">
                            {integration.error_message}
                          </div>
                        </div>
                      </div>
                    </div>
                  )}
                </div>
              );
            })}
        </div>
      )}

      {/* Add integration modal */}
      {showAdd && (
        <div className="fixed inset-0 z-50 flex items-center justify-center p-4">
          <div
            className="absolute inset-0 bg-black/30 backdrop-blur-sm"
            onClick={() => setShowAdd(false)}
          />
          <div className="relative bg-white dark:bg-gray-900 border border-gray-200 dark:border-gray-800 rounded-2xl shadow-xl w-full max-w-lg max-h-[90vh] overflow-y-auto">
            <div className="flex items-center justify-between p-5 border-b border-gray-200 dark:border-gray-800">
              <h2 className="text-base font-semibold text-gray-900 dark:text-white">
                {addType
                  ? `Connect ${INTEGRATION_DEFS[addType]?.label}`
                  : "Connect Integration"}
              </h2>
              <button
                onClick={() => setShowAdd(false)}
                className="p-1 text-gray-400 hover:text-gray-600"
              >
                <X className="w-5 h-5" />
              </button>
            </div>

            <div className="p-5">
              {!addType ? (
                <div className="space-y-2">
                  {availableTypes.map((type) => {
                    const def = INTEGRATION_DEFS[type];
                    const oauthAvailable = oauthProviders[type]?.configured;
                    return (
                      <button
                        key={type}
                        onClick={() => {
                          setAddType(type);
                          setUseManualEntry(false);
                        }}
                        className="w-full flex items-center gap-3 p-3 rounded-xl border border-gray-200 dark:border-gray-700 hover:border-blue-300 dark:hover:border-blue-700 hover:bg-blue-50/50 dark:hover:bg-blue-900/10 transition-colors text-left"
                      >
                        <span className="text-2xl">{def.icon}</span>
                        <div className="flex-1">
                          <div className="text-sm font-medium text-gray-900 dark:text-white">
                            {def.label}
                          </div>
                          <div className="text-xs text-gray-500">{def.description}</div>
                        </div>
                        {oauthAvailable && (
                          <span className="px-2 py-0.5 bg-green-100 dark:bg-green-900/30 text-green-700 dark:text-green-400 text-xs font-medium rounded-full">
                            1-click
                          </span>
                        )}
                      </button>
                    );
                  })}
                </div>
              ) : oauthProviders[addType]?.configured && !useManualEntry ? (
                <div className="space-y-4">
                  <div className="text-center py-4">
                    <span className="text-4xl mb-3 block">{INTEGRATION_DEFS[addType]?.icon}</span>
                    <h3 className="text-sm font-semibold text-gray-900 dark:text-white mb-1">
                      Connect {INTEGRATION_DEFS[addType]?.label}
                    </h3>
                    <p className="text-xs text-gray-500 max-w-xs mx-auto">
                      {addType === "notion"
                        ? "You'll be redirected to Notion to authorize access. No manual page sharing needed."
                        : "You'll be redirected to GitHub to authorize access to your repositories."}
                    </p>
                  </div>

                  <a
                    href={oauthProviders[addType]?.start_url || `/api/v1/oauth/start/${addType}`}
                    className="w-full flex items-center justify-center gap-2 px-4 py-3 text-sm font-medium bg-blue-600 text-white rounded-lg hover:bg-blue-700"
                  >
                    <ExternalLink className="w-4 h-4" />
                    Connect with {INTEGRATION_DEFS[addType]?.label}
                  </a>

                  <div className="flex items-center gap-2 pt-2">
                    <button
                      onClick={() => {
                        setAddType("");
                        setUseManualEntry(false);
                      }}
                      className="px-3 py-2 text-sm font-medium text-gray-600 dark:text-gray-400 border border-gray-200 dark:border-gray-700 rounded-lg hover:bg-gray-50 dark:hover:bg-gray-800"
                    >
                      Back
                    </button>
                    <button
                      onClick={() => setUseManualEntry(true)}
                      className="text-xs text-gray-400 hover:text-gray-600 dark:hover:text-gray-300 ml-auto"
                    >
                      Use manual token instead
                    </button>
                  </div>
                </div>
              ) : (
                <div className="space-y-4">
                  {INTEGRATION_DEFS[addType]?.instructions && (
                    <div className="p-3 bg-blue-50 dark:bg-blue-900/20 border border-blue-200 dark:border-blue-800 rounded-lg">
                      <div className="text-xs font-medium text-blue-800 dark:text-blue-300 mb-1">
                        Setup Instructions
                      </div>
                      <pre className="text-xs text-blue-700 dark:text-blue-400 whitespace-pre-wrap font-sans">
                        {INTEGRATION_DEFS[addType].instructions}
                      </pre>
                    </div>
                  )}

                  {INTEGRATION_DEFS[addType]?.fields.map((field) => (
                    <div key={field.key}>
                      <label className="block text-sm font-medium text-gray-700 dark:text-gray-300 mb-1">
                        {field.label}
                      </label>
                      <input
                        type={field.sensitive ? "password" : "text"}
                        placeholder={field.placeholder}
                        value={addConfig[field.key] || ""}
                        onChange={(e) =>
                          setAddConfig((prev) => ({ ...prev, [field.key]: e.target.value }))
                        }
                        className="w-full text-sm border border-gray-200 dark:border-gray-700 bg-gray-50 dark:bg-gray-800 rounded-lg px-3 py-2 focus:outline-none focus:ring-2 focus:ring-blue-500"
                      />
                    </div>
                  ))}

                  {validationError && (
                    <div className="p-2.5 bg-red-50 dark:bg-red-900/20 border border-red-200 dark:border-red-800 rounded-lg">
                      <div className="flex items-center gap-2 text-xs text-red-700 dark:text-red-400">
                        <XCircle className="w-4 h-4 shrink-0" />
                        {validationError}
                      </div>
                    </div>
                  )}

                  <div className="flex gap-2 pt-2">
                    <button
                      onClick={() => {
                        setAddType("");
                        setAddConfig({});
                        setValidationError("");
                      }}
                      className="px-3 py-2 text-sm font-medium text-gray-600 dark:text-gray-400 border border-gray-200 dark:border-gray-700 rounded-lg hover:bg-gray-50 dark:hover:bg-gray-800"
                    >
                      Back
                    </button>
                    <button
                      onClick={handleValidateAndSave}
                      disabled={validating || saving}
                      className="flex-1 flex items-center justify-center gap-2 px-3 py-2 text-sm font-medium bg-blue-600 text-white rounded-lg hover:bg-blue-700 disabled:opacity-50"
                    >
                      {validating ? (
                        <>
                          <Loader2 className="w-4 h-4 animate-spin" />
                          Validating...
                        </>
                      ) : saving ? (
                        <>
                          <Loader2 className="w-4 h-4 animate-spin" />
                          Connecting...
                        </>
                      ) : (
                        <>
                          <CheckCircle2 className="w-4 h-4" />
                          Validate & Connect
                        </>
                      )}
                    </button>
                  </div>
                </div>
              )}
            </div>
          </div>
        </div>
      )}
    </div>
  );
}
