import type { ExtensionAPI } from "@earendil-works/pi-coding-agent";
import { visualRead } from "./read.ts";
import { registerSubagent } from "./subagent.ts";

const efficiencyGuidelines = [
  "Make useful progress in each interaction while preserving task quality, careful reasoning, and final verification.",
  "Issue independent tool calls in parallel in the same turn, such as reading several files, inspecting related images, or running independent checks. Combine predictable steps that need no intermediate judgment into one command, such as saving a script, running it, and reporting key results. Automate repetitive work in batches.",
  "For long computations, wait for completion or make independent progress while they run. Match checks to the expected runtime. A loop inside one command can wait for completion, failure, or a timeout. Avoid frequent status queries, rereading unchanged logs, and checking files before they are likely to be ready.",
  "Filter and summarize large results programmatically. Inspect distributions, anomalies, representative samples, and key candidates as needed. Keep full results on disk for selective inspection. Reuse findings, scripts, and intermediate data to avoid repeated reading, decoding, feature extraction, and analysis.",
  "Before expensive computation or complex implementation, test critical dependencies and assumptions with low-cost checks or a representative sample. Focus further exploration on unresolved uncertainties and opportunities to improve the result.",
];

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
