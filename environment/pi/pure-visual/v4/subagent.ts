import { join } from "node:path";
import {
  createAgentSession, DefaultResourceLoader, getAgentDir, SessionManager,
  type ExtensionAPI, type ExtensionFactory,
} from "@earendil-works/pi-coding-agent";
import { Type } from "typebox";
import { workerPrompt } from "./prompt.ts";

export function registerSubagent(pi: ExtensionAPI, registerBase: ExtensionFactory) {
  pi.registerTool({
    name: "subagent",
    label: "Subagent",
    promptSnippet: "Delegate a task to an agent with its own context and a shared workspace",
    description: "Delegate a self-contained task to a subagent with its own context. It shares your workspace and has the same four basic tools. This call waits for the subagent to finish and returns its final response.",
    parameters: Type.Object({
      task: Type.String({ minLength: 1, description: "Describe the objective, provide the necessary context and file paths, and specify the expected outputs." }),
    }),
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
