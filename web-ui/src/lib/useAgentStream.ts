"use client";

import { useState, useCallback, useRef } from "react";

export interface AgentMessage {
  id: string;
  role: "user" | "assistant" | "system";
  content: string;
  timestamp: Date;
  confidence?: number;
  sourcesCount?: number;
  isStreaming?: boolean;
}

interface UseAgentStreamOptions {
  teamId: string;
  channelId?: string;
  useCase?: string;
  onComplete?: (result: { answer: string; confidence: number }) => void;
  onError?: (error: string) => void;
}

export function useAgentStream(options: UseAgentStreamOptions) {
  const { teamId, channelId, useCase = "helpdesk", onComplete, onError } =
    options;

  const [messages, setMessages] = useState<AgentMessage[]>([]);
  const [isStreaming, setIsStreaming] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const abortControllerRef = useRef<AbortController | null>(null);
  const conversationHistoryRef = useRef<
    { role: string; content: string }[]
  >([]);

  const sendMessage = useCallback(
    async (userMessage: string) => {
      if (isStreaming) return;

      setError(null);
      setIsStreaming(true);

      const userMsgId = `user-${Date.now()}`;
      const userMsg: AgentMessage = {
        id: userMsgId,
        role: "user",
        content: userMessage,
        timestamp: new Date(),
      };
      setMessages((prev) => [...prev, userMsg]);

      const assistantMsgId = `assistant-${Date.now()}`;
      const assistantMsg: AgentMessage = {
        id: assistantMsgId,
        role: "assistant",
        content: "",
        timestamp: new Date(),
        isStreaming: true,
      };
      setMessages((prev) => [...prev, assistantMsg]);

      abortControllerRef.current = new AbortController();

      try {
        const response = await fetch("/api/chat/stream", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({
            team_id: teamId,
            channel_id: channelId,
            message: userMessage,
            use_case: useCase,
            conversation_history: conversationHistoryRef.current.slice(-10),
          }),
          signal: abortControllerRef.current.signal,
        });

        if (!response.ok) {
          const errorData = await response.json().catch(() => ({}));
          throw new Error(
            errorData.error || `HTTP ${response.status}`
          );
        }

        const reader = response.body?.getReader();
        if (!reader) throw new Error("No response body");

        const decoder = new TextDecoder();
        let buffer = "";
        let fullAnswer = "";
        let confidence = 0;

        while (true) {
          const { done, value } = await reader.read();
          if (done) break;

          buffer += decoder.decode(value, { stream: true });
          const lines = buffer.split("\n");
          buffer = lines.pop() || "";

          let currentEventType = "";

          for (const line of lines) {
            if (line.startsWith("event: ")) {
              currentEventType = line.slice(7).trim();
            } else if (line.startsWith("data: ")) {
              try {
                const data = JSON.parse(line.slice(6));
                const eventType = currentEventType || data.type;

                switch (eventType) {
                  case "start":
                    break;

                  case "context":
                    confidence = data.confidence || 0;
                    setMessages((prev) =>
                      prev.map((m) =>
                        m.id === assistantMsgId
                          ? {
                              ...m,
                              confidence: data.confidence,
                              sourcesCount: data.sources_count,
                            }
                          : m
                      )
                    );
                    break;

                  case "delta": {
                    const content = data.content || "";
                    fullAnswer += content;
                    setMessages((prev) =>
                      prev.map((m) =>
                        m.id === assistantMsgId
                          ? { ...m, content: m.content + content }
                          : m
                      )
                    );
                    break;
                  }

                  case "complete":
                    setMessages((prev) =>
                      prev.map((m) =>
                        m.id === assistantMsgId
                          ? {
                              ...m,
                              isStreaming: false,
                              confidence: data.confidence,
                            }
                          : m
                      )
                    );
                    conversationHistoryRef.current.push(
                      { role: "user", content: userMessage },
                      { role: "assistant", content: fullAnswer }
                    );
                    onComplete?.({
                      answer: fullAnswer,
                      confidence: data.confidence,
                    });
                    break;

                  case "error":
                    setError(data.error);
                    setMessages((prev) =>
                      prev.map((m) =>
                        m.id === assistantMsgId
                          ? {
                              ...m,
                              content: `Error: ${data.error}`,
                              isStreaming: false,
                            }
                          : m
                      )
                    );
                    onError?.(data.error);
                    break;
                }

                currentEventType = "";
              } catch {
                // incomplete JSON, will retry next chunk
              }
            }
          }
        }
      } catch (err) {
        if ((err as Error).name === "AbortError") {
          setMessages((prev) =>
            prev.map((m) =>
              m.id === assistantMsgId
                ? {
                    ...m,
                    content: m.content || "Cancelled",
                    isStreaming: false,
                  }
                : m
            )
          );
        } else {
          const errorMessage =
            (err as Error).message || "Failed to get response";
          setError(errorMessage);
          setMessages((prev) =>
            prev.map((m) =>
              m.id === assistantMsgId
                ? {
                    ...m,
                    content: `Error: ${errorMessage}`,
                    isStreaming: false,
                  }
                : m
            )
          );
          onError?.(errorMessage);
        }
      } finally {
        setIsStreaming(false);
        abortControllerRef.current = null;
      }
    },
    [isStreaming, teamId, channelId, useCase, onComplete, onError]
  );

  const cancel = useCallback(() => {
    abortControllerRef.current?.abort();
  }, []);

  const reset = useCallback(() => {
    setMessages([]);
    setError(null);
    conversationHistoryRef.current = [];
  }, []);

  return { messages, isStreaming, error, sendMessage, cancel, reset };
}
