"use client";
import { useState } from "react";
import { ApiError, setChaos, type SessionCredentials } from "@/lib/api/client";

const modes = [
  ["llm_timeout", "LLM timeout"],
  ["llm_rate_limit", "LLM rate limit"],
  ["vector_db_down", "Vector DB down"],
  ["stt_failure", "STT failure"],
  ["tts_failure", "TTS failure"],
  ["slow_response", "Slow response"],
] as const;
const tools = ["verify_identity", "get_subscription_tier", "get_contract_status", "fetch_tier_docs", "execute_action"];

export function ChaosPanel({ credentials }: { credentials: SessionCredentials | null }) {
  const [active, setActive] = useState<string[]>([]);
  const [tool, setTool] = useState("execute_action");
  const [notice, setNotice] = useState("");
  const update = async (mode: string, enabled: boolean, selectedTool?: string) => {
    if (!credentials) return;
    setActive((current) =>
      mode === "reset_all" ? [] : enabled ? [...new Set([...current, mode])] : current.filter((item) => item !== mode),
    );
    try {
      const result = await setChaos(credentials, mode, enabled, selectedTool);
      setActive(result.modes);
      setNotice(result.modes.length ? `Active: ${result.modes.join(", ")}` : "All chaos modes reset.");
    } catch (error) {
      setNotice(
        error instanceof ApiError && error.status === 404
          ? "Chaos controls are disabled on this server."
          : "Chaos update failed safely.",
      );
    }
  };
  return (
    <details className="chaos-panel">
      <summary>Chaos lab</summary>
      <p>Session-only failure injection</p>
      {modes.map(([mode, label]) => (
        <label key={mode}>
          <input
            type="checkbox"
            checked={active.includes(mode)}
            onChange={(event) => void update(mode, event.target.checked)}
          />
          {label}
        </label>
      ))}
      <label>
        Tool failure
        <select value={tool} onChange={(event) => setTool(event.target.value)}>
          {tools.map((name) => (
            <option key={name}>{name}</option>
          ))}
        </select>
        <input
          aria-label="Enable tool failure"
          type="checkbox"
          checked={active.includes("tool_failure")}
          onChange={(event) => void update("tool_failure", event.target.checked, tool)}
        />
      </label>
      <button type="button" onClick={() => void update("reset_all", true)}>
        Reset all
      </button>
      {notice && <small role="status">{notice}</small>}
    </details>
  );
}
