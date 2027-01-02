import type { ExtensionAPI } from "@earendil-works/pi-coding-agent";
import { visualRead } from "./read.ts";

export default function (pi: ExtensionAPI) {
  pi.registerTool(visualRead());
}
