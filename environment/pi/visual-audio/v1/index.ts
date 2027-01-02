import type { ExtensionAPI } from "@earendil-works/pi-coding-agent";
import { Type } from "typebox";
import { filePath, mediaFilename, visualRead } from "./read.ts";
import { prepareMedia, hasMediaHeader } from "./read-media.ts";
import { attachMedia, saveAttachment } from "./google-media.ts";

export default function (pi: ExtensionAPI) {
  const base = visualRead();
  pi.registerTool({
    ...base,
    description: base.description.replace("Supports text files and images (jpg, png, gif, webp, bmp).",
      "Supports text, images, audio, and video. For long media files, select a time range."),
    parameters: Type.Object({
      ...base.parameters.properties,
      start_seconds: Type.Optional(Type.Number({ minimum: 0, description: "Start time in seconds for audio or video." })),
      end_seconds: Type.Optional(Type.Number({ exclusiveMinimum: 0, description: "End time in seconds for audio or video." })),
      fps: Type.Optional(Type.Number({ exclusiveMinimum: 0, description: "Video frames per second. Defaults to 1." })),
    }),
    async execute(id, args, signal, update, ctx) {
      const path = filePath(args.path, ctx.cwd);
      const ranged = args.start_seconds !== undefined || args.end_seconds !== undefined || args.fps !== undefined;
      if (!ranged && !mediaFilename(path) && !await hasMediaHeader(path)) {
        return base.execute(id, args, signal, update, ctx);
      }
      if (ctx.model?.api !== "google-generative-ai") throw new Error("Audio and video require the Google native API.");
      if (args.offset !== undefined || args.limit !== undefined) throw new Error("offset and limit apply to text files.");
      const media = await prepareMedia(path, args, signal);
      return saveAttachment(media);
    },
  });
  pi.on("before_provider_request", (event, ctx) => attachMedia(event.payload, ctx.model));
}
