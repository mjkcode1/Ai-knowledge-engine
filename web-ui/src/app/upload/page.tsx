"use client";

import { useState, useCallback } from "react";
import { Upload, FileText, Link, Check, X, Loader2 } from "lucide-react";

interface UploadResult {
  filename: string;
  status: string;
  chunks: number;
  accepted: number;
}

export default function UploadPage() {
  const [files, setFiles] = useState<File[]>([]);
  const [url, setUrl] = useState("");
  const [uploading, setUploading] = useState(false);
  const [results, setResults] = useState<UploadResult[]>([]);
  const [textContent, setTextContent] = useState("");
  const [textTitle, setTextTitle] = useState("");

  const handleFileDrop = useCallback((e: React.DragEvent) => {
    e.preventDefault();
    const dropped = Array.from(e.dataTransfer.files);
    setFiles((prev) => [...prev, ...dropped]);
  }, []);

  const handleFileSelect = useCallback(
    (e: React.ChangeEvent<HTMLInputElement>) => {
      if (e.target.files) {
        setFiles((prev) => [...prev, ...Array.from(e.target.files!)]);
      }
    },
    []
  );

  const uploadFiles = async () => {
    setUploading(true);
    const newResults: UploadResult[] = [];

    for (const file of files) {
      try {
        const content = await file.text();
        const res = await fetch(
          "/api/v1/knowledge/default",
          {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({
              action: "ingest-file",
              team_id: process.env.NEXT_PUBLIC_TEAM_ID || "00000000-0000-0000-0000-000000000002",
              content: content.slice(0, 10000),
              filename: file.name,
            }),
          }
        );
        const data = await res.json();
        newResults.push({
          filename: file.name,
          status: data.result?.status || "error",
          chunks: data.result?.chunks || 0,
          accepted: data.result?.accepted || 0,
        });
      } catch (err) {
        newResults.push({
          filename: file.name,
          status: "error",
          chunks: 0,
          accepted: 0,
        });
      }
    }

    setResults((prev) => [...prev, ...newResults]);
    setFiles([]);
    setUploading(false);
  };

  const uploadUrl = async () => {
    if (!url.trim()) return;
    setUploading(true);
    try {
      const res = await fetch(
        "/api/v1/knowledge/default",
        {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({
            action: "ingest-url",
            team_id: process.env.NEXT_PUBLIC_TEAM_ID || "00000000-0000-0000-0000-000000000002",
            url: url.trim(),
          }),
        }
      );
      const data = await res.json();
      setResults((prev) => [
        ...prev,
        {
          filename: url,
          status: data.result?.status || "error",
          chunks: data.result?.chunks || 0,
          accepted: data.result?.accepted || 0,
        },
      ]);
      setUrl("");
    } catch {
      setResults((prev) => [
        ...prev,
        { filename: url, status: "error", chunks: 0, accepted: 0 },
      ]);
    }
    setUploading(false);
  };

  const uploadText = async () => {
    if (!textContent.trim()) return;
    setUploading(true);
    try {
      const res = await fetch(
        "/api/v1/knowledge/default",
        {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({
            action: "ingest-file",
            team_id: process.env.NEXT_PUBLIC_TEAM_ID || "00000000-0000-0000-0000-000000000002",
            content: textContent,
            filename: textTitle || "manual-input",
          }),
        }
      );
      const data = await res.json();
      setResults((prev) => [
        ...prev,
        {
          filename: textTitle || "manual-input",
          status: data.result?.status || "error",
          chunks: data.result?.chunks || 0,
          accepted: data.result?.accepted || 0,
        },
      ]);
      setTextContent("");
      setTextTitle("");
    } catch {
      setResults((prev) => [
        ...prev,
        { filename: textTitle, status: "error", chunks: 0, accepted: 0 },
      ]);
    }
    setUploading(false);
  };

  return (
    <div className="p-6 max-w-4xl mx-auto">
      <div className="flex items-center gap-3 mb-8">
        <Upload className="w-6 h-6 text-blue-600" />
        <div>
          <h1 className="text-xl font-bold text-gray-900 dark:text-white">
            Feed Knowledge
          </h1>
          <p className="text-sm text-gray-500">
            Upload documents, paste URLs, or type knowledge directly
          </p>
        </div>
      </div>

      <div className="grid gap-6">
        {/* File Upload */}
        <div className="bg-white dark:bg-gray-900 rounded-xl border border-gray-200 dark:border-gray-700 p-6">
          <h2 className="text-sm font-semibold mb-3 flex items-center gap-2">
            <FileText className="w-4 h-4" /> Upload Files
          </h2>
          <div
            onDrop={handleFileDrop}
            onDragOver={(e) => e.preventDefault()}
            className="border-2 border-dashed border-gray-300 dark:border-gray-600 rounded-lg p-8 text-center hover:border-blue-400 transition-colors"
          >
            <Upload className="w-8 h-8 mx-auto mb-2 text-gray-400" />
            <p className="text-sm text-gray-500 mb-2">
              Drag & drop files here, or{" "}
              <label className="text-blue-600 cursor-pointer hover:underline">
                browse
                <input
                  type="file"
                  multiple
                  className="hidden"
                  onChange={handleFileSelect}
                  accept=".md,.txt,.csv,.pdf,.docx"
                />
              </label>
            </p>
            <p className="text-xs text-gray-400">
              Supports: .md, .txt, .csv, .pdf, .docx
            </p>
          </div>
          {files.length > 0 && (
            <div className="mt-3">
              {files.map((f, i) => (
                <div
                  key={i}
                  className="flex items-center gap-2 py-1 text-sm"
                >
                  <FileText className="w-3 h-3 text-gray-400" />
                  <span>{f.name}</span>
                  <span className="text-xs text-gray-400">
                    ({(f.size / 1024).toFixed(1)} KB)
                  </span>
                  <button
                    onClick={() =>
                      setFiles((prev) => prev.filter((_, j) => j !== i))
                    }
                    className="ml-auto p-1 hover:bg-gray-100 dark:hover:bg-gray-800 rounded"
                  >
                    <X className="w-3 h-3" />
                  </button>
                </div>
              ))}
              <button
                onClick={uploadFiles}
                disabled={uploading}
                className="mt-2 px-4 py-2 bg-blue-600 text-white rounded-lg text-sm hover:bg-blue-700 disabled:opacity-50"
              >
                {uploading ? (
                  <Loader2 className="w-4 h-4 animate-spin inline mr-1" />
                ) : null}
                Upload {files.length} file{files.length > 1 ? "s" : ""}
              </button>
            </div>
          )}
        </div>

        {/* URL Input */}
        <div className="bg-white dark:bg-gray-900 rounded-xl border border-gray-200 dark:border-gray-700 p-6">
          <h2 className="text-sm font-semibold mb-3 flex items-center gap-2">
            <Link className="w-4 h-4" /> Ingest URL
          </h2>
          <div className="flex gap-2">
            <input
              value={url}
              onChange={(e) => setUrl(e.target.value)}
              placeholder="https://docs.google.com/document/d/..."
              className="flex-1 px-3 py-2 text-sm rounded-lg border border-gray-200 dark:border-gray-700 bg-gray-50 dark:bg-gray-950"
            />
            <button
              onClick={uploadUrl}
              disabled={uploading || !url.trim()}
              className="px-4 py-2 bg-blue-600 text-white rounded-lg text-sm hover:bg-blue-700 disabled:opacity-50"
            >
              Ingest
            </button>
          </div>
        </div>

        {/* Text Input */}
        <div className="bg-white dark:bg-gray-900 rounded-xl border border-gray-200 dark:border-gray-700 p-6">
          <h2 className="text-sm font-semibold mb-3 flex items-center gap-2">
            <FileText className="w-4 h-4" /> Paste Text
          </h2>
          <input
            value={textTitle}
            onChange={(e) => setTextTitle(e.target.value)}
            placeholder="Title (e.g., Q1 Strategy Doc)"
            className="w-full px-3 py-2 text-sm rounded-lg border border-gray-200 dark:border-gray-700 bg-gray-50 dark:bg-gray-950 mb-2"
          />
          <textarea
            value={textContent}
            onChange={(e) => setTextContent(e.target.value)}
            placeholder="Paste document content here..."
            rows={6}
            className="w-full px-3 py-2 text-sm rounded-lg border border-gray-200 dark:border-gray-700 bg-gray-50 dark:bg-gray-950"
          />
          <button
            onClick={uploadText}
            disabled={uploading || !textContent.trim()}
            className="mt-2 px-4 py-2 bg-blue-600 text-white rounded-lg text-sm hover:bg-blue-700 disabled:opacity-50"
          >
            Teach
          </button>
        </div>

        {/* Results */}
        {results.length > 0 && (
          <div className="bg-white dark:bg-gray-900 rounded-xl border border-gray-200 dark:border-gray-700 p-6">
            <h2 className="text-sm font-semibold mb-3">Results</h2>
            <div className="space-y-2">
              {results.map((r, i) => (
                <div
                  key={i}
                  className="flex items-center gap-3 py-2 border-b border-gray-100 dark:border-gray-800 last:border-0"
                >
                  {r.status === "ingested" || r.accepted > 0 ? (
                    <Check className="w-4 h-4 text-green-500" />
                  ) : r.status === "error" ? (
                    <X className="w-4 h-4 text-red-500" />
                  ) : (
                    <FileText className="w-4 h-4 text-gray-400" />
                  )}
                  <span className="text-sm flex-1 truncate">{r.filename}</span>
                  <span className="text-xs text-gray-500">
                    {r.chunks} chunks, {r.accepted} accepted
                  </span>
                </div>
              ))}
            </div>
          </div>
        )}
      </div>
    </div>
  );
}
