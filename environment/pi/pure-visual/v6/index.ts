import type { ExtensionAPI } from "@earendil-works/pi-coding-agent";
import { visualRead } from "./read.ts";
import { efficiencyGuidelines } from "./prompt.ts";
import { registerSubagent } from "./subagent.ts";

function registerBase(pi: ExtensionAPI) {
  pi.registerTool(visualRead());
  pi.on("before_agent_start", (event) => {
    event.systemPromptOptions.promptGuidelines.push(...efficiencyGuidelines);
  });
}

export default function (pi: ExtensionAPI) {
  registerBase(pi);
  registerSubagent(pi, registerBase);
}
