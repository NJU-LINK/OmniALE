import type { ExtensionAPI } from "@earendil-works/pi-coding-agent";
import { mainPrompt } from "./prompt.ts";
import { visualRead } from "./read.ts";
import { registerSubagent } from "./subagent.ts";

function registerBase(pi: ExtensionAPI) {
  pi.registerTool(visualRead());
}

export default function (pi: ExtensionAPI) {
  registerBase(pi);
  registerSubagent(pi, registerBase);
  pi.on("before_agent_start", ({ systemPromptOptions }) => {
    systemPromptOptions.appendSystemPrompt = [systemPromptOptions.appendSystemPrompt, mainPrompt]
      .filter(Boolean).join("\n\n");
  });
}
