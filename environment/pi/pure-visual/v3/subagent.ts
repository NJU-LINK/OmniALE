import { join } from "node:path";
import {
  createAgentSession, DefaultResourceLoader, getAgentDir, SessionManager,
  type ExtensionAPI, type ExtensionFactory,
} from "@earendil-works/pi-coding-agent";
import { Type } from "typebox";

const workerPrompt = `You are an independent subagent working on a delegated task in a shared workspace.
Follow the rules in /workspace/ENVIRONMENT.md and /workspace/instruction.md. Focus on the assigned task and choose your methods and tools autonomously.
Return concise findings, supporting evidence, relevant file paths, and remaining uncertainties. Keep detailed intermediate results in the workspace when useful.`;

export function registerSubagent(pi: ExtensionAPI, registerBase: ExtensionFactory) {
  pi.registerTool({
    name: "subagent",
    label: "Subagent",
    description: "Delegate a self-contained task to an independent agent with its own context, the same base tools, and a shared workspace. Returns the agent's final response.",
    parameters: Type.Object({
      task: Type.String({ minLength: 1, description: "The task, necessary background, objectives, relevant file paths, and expected results." }),
    }),
    promptGuidelines: [
      "Consider using subagent for independent work that needs substantial exploration or generates large intermediate results. You can delegate independent tasks in parallel in the same turn.",
      "Subagents cannot see your conversation history. Give each one the context it needs and coordinate responsibilities to avoid duplicate work and conflicting file changes.",
    ],
    async execute(_id, { task }, signal, _update, ctx) {
      const { cwd, model, thinkingLevel } = ctx;
      if (!model) throw new Error("Subagent requires an active model.");
      signal?.throwIfAborted();

      const agentDir = getAgentDir();
      const resourceLoader = new DefaultResourceLoader({
        cwd, agentDir, noExtensions: true,
        extensionFactories: [registerBase],
        appendSystemPrompt: [workerPrompt],
      });
      await resourceLoader.reload();
      const [error] = resourceLoader.getExtensions().errors;
      if (error) throw new Error(`Subagent extension failed to load: ${error.error}`);
      const sessionManager = SessionManager.create(cwd, join(agentDir, "subagents"), {
        parentSession: ctx.sessionManager.getSessionFile(),
      });
      const { session } = await createAgentSession({
        cwd, model, thinkingLevel, resourceLoader, sessionManager,
      });
      const abort = () => { void session.abort(); };
      signal?.addEventListener("abort", abort, { once: true });
      try {
        signal?.throwIfAborted();
        // Record usage as each request finishes, even if a later turn fails or times out.
        session.subscribe(event => {
          const item = event.type === "message_end" ? event.message
            : event.type === "compaction_end" ? event.result
            : event.type === "entry_appended" ? event.entry
            : undefined;
          if (item && "usage" in item && item.usage) {
            pi.appendUsage({
              kind: "subagent", provider: model.provider, model: model.id,
              usage: item.usage, note: session.sessionId,
            });
          }
        });
        await session.prompt(task, { expandPromptTemplates: false });
        signal?.throwIfAborted();
        const last = session.messages.findLast(m => m.role === "assistant");
        if (!last || last.stopReason !== "stop") {
          throw new Error(last?.errorMessage || `Subagent stopped: ${last?.stopReason ?? "no reply"}`);
        }
        const text = session.getLastAssistantText();
        if (!text?.trim()) throw new Error("Subagent returned no text.");
        return { content: [{ type: "text", text }], details: { sessionId: session.sessionId } };
      } finally {
        signal?.removeEventListener("abort", abort);
        session.dispose();
      }
    },
  });
}
