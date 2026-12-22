"use client";

import { clsx } from "clsx";
import { Bot, User, Loader2 } from "lucide-react";
import type { AgentMessage } from "@/lib/useAgentStream";

function escapeHtml(str: string): string {
  return str
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;")
    .replace(/'/g, "&#039;");
}

function renderMarkdown(text: string): string {
  return escapeHtml(text)
    .replace(/\*\*(.*?)\*\*/g, "<strong>$1</strong>")
    .replace(
      /`(.*?)`/g,
      '<code class="bg-gray-100 dark:bg-gray-800 px-1 rounded text-sm">$1</code>'
    )
    .replace(
      /\[(\d+)\]/g,
      '<sup class="text-blue-500 font-medium text-xs">[$1]</sup>'
    );
}

export function ChatMessage({ message }: { message: AgentMessage }) {
  const isUser = message.role === "user";

  return (
    <div className={clsx("mb-6", isUser ? "flex justify-end" : "")}>
      <div
        className={clsx("flex gap-3 max-w-3xl", isUser ? "flex-row-reverse" : "")}
      >
        <div className="flex-shrink-0 mt-1">
          {isUser ? (
            <div className="w-8 h-8 rounded-lg bg-gray-200 dark:bg-gray-700 flex items-center justify-center">
              <User className="w-4 h-4 text-gray-600 dark:text-gray-300" />
            </div>
          ) : (
            <div className="w-8 h-8 rounded-lg bg-gradient-to-br from-blue-600 to-indigo-600 flex items-center justify-center">
              <Bot className="w-4 h-4 text-white" />
            </div>
          )}
        </div>

        <div className="flex-1 min-w-0">
          <div
            className={clsx(
              "flex items-center gap-2 mb-1",
              isUser ? "justify-end" : ""
            )}
          >
            <span className="text-sm font-bold text-gray-900 dark:text-white">
              {isUser ? "You" : "Agent"}
            </span>
            {!isUser && (
              <span className="text-xs text-gray-600 bg-gray-100 dark:bg-gray-800 px-1.5 py-0.5 rounded uppercase font-bold">
                AI
              </span>
            )}
            {message.confidence !== undefined && !message.isStreaming && (
              <span
                className={clsx(
                  "text-xs px-1.5 py-0.5 rounded font-medium",
                  message.confidence > 0.7
                    ? "bg-green-100 text-green-700 dark:bg-green-900/30 dark:text-green-400"
                    : message.confidence > 0.3
                      ? "bg-yellow-100 text-yellow-700 dark:bg-yellow-900/30 dark:text-yellow-400"
                      : "bg-red-100 text-red-700 dark:bg-red-900/30 dark:text-red-400"
                )}
              >
                {(message.confidence * 100).toFixed(0)}% confident
              </span>
            )}
          </div>

          {isUser ? (
            <div className="text-gray-800 dark:text-gray-200 text-sm leading-relaxed bg-gray-100 dark:bg-gray-800 rounded-lg px-4 py-2.5 inline-block">
              {message.content}
            </div>
          ) : (
            <div className="text-gray-800 dark:text-gray-200 text-sm leading-relaxed">
              {message.isStreaming && !message.content ? (
                <div className="flex items-center gap-2 text-gray-500">
                  <Loader2 className="w-4 h-4 animate-spin" />
                  <span className="text-sm">Thinking...</span>
                </div>
              ) : (
                <div className="prose-chat">
                  {message.content.split("\n").map((line, i) => (
                    <p
                      key={i}
                      className="mb-1"
                      dangerouslySetInnerHTML={{ __html: renderMarkdown(line) }}
                    />
                  ))}
                  {message.isStreaming && (
                    <span className="inline-block w-2 h-4 bg-blue-500 animate-pulse ml-0.5" />
                  )}
                </div>
              )}
            </div>
          )}
        </div>
      </div>
    </div>
  );
}
