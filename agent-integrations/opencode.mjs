import { spawn } from "node:child_process";
import { readFileSync } from "node:fs";

function captureEnabled() {
  try { return JSON.parse(readFileSync(SETTINGS, "utf8")).capture_content === true; }
  catch { return false; }
}

export const LeaderOSAMC = async ({ directory }) => {
  // Serialize writes so prompt and idle notifications cannot overtake SessionStart.
  let pending = Promise.resolve();
  const started = new Set();
  const send = (session_id, hook_event_name, prompt) => {
    if (typeof session_id !== "string") return;
    pending = pending.then(() => new Promise((resolve) => {
      const child = spawn(...REPORTER, { stdio: ["pipe", "ignore", "ignore"] });
      child.once("error", resolve);
      child.once("close", resolve);
      child.stdin.on("error", () => {});
      child.stdin.end(JSON.stringify({ session_id, hook_event_name, cwd: directory, prompt }));
    })).catch(() => {});
  };
  const start = (id) => {
    if (typeof id !== "string" || started.has(id)) return;
    started.add(id);
    send(id, "SessionStart");
  };
  return {
    "chat.message": async ({ sessionID }, { parts }) => {
      start(sessionID);
      const prompt = captureEnabled() ? parts.filter((part) => part.type === "text" && !part.synthetic)
        .map((part) => part.text).join("\n").slice(0, 16000) : undefined;
      send(sessionID, "UserPromptSubmit", prompt);
      await pending;
    },
    event: async ({ event }) => {
      if (event.type === "session.created") start(event.properties.info.id);
      if (event.type === "session.idle" && started.has(event.properties.sessionID)) {
        send(event.properties.sessionID, "Stop");
      }
      if (event.type === "session.deleted" && started.delete(event.properties.info.id)) {
        send(event.properties.info.id, "SessionEnd");
      }
      await pending;
    },
  };
};
