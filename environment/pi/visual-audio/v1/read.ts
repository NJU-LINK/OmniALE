import { createReadToolDefinition } from "@earendil-works/pi-coding-agent";
import { homedir } from "node:os";
import { resolve } from "node:path";

export function filePath(path: string, cwd: string) {
  const name = path.replace(/^@/, "").replace(/^~(?=\/|$)/, homedir());
  return resolve(cwd, name);
}

export function mediaFilename(path: string) {
  return /\.(mp4|m4v|mkv|mov|avi|webm|mpe?g|mts|m2ts|3gp|wav|mp3|flac|ogg|oga|opus|aac|m4a|aiff?)$/i.test(path);
}

export function visualRead() {
  // Pi counts base64 bytes when enforcing the image limit.
  const maxBytes = 4 * Math.ceil(512 * 1024 / 3);
  const base = createReadToolDefinition(process.cwd(), {
    resizeOptions: { maxWidth: 1280, maxHeight: 1280, maxBytes, jpegQuality: 80 },
  });
  return {
    ...base,
    description: base.description.replace("Images are sent", "Images are resized as needed and sent"),
    execute(id, args, signal, update, ctx) {
      const resize = ctx.model?.inputLimits?.images?.resize;
      const limits = {
        maxWidth: Math.min(1280, resize?.maxWidth ?? 1280),
        maxHeight: Math.min(1280, resize?.maxHeight ?? 1280),
        maxBytes: Math.min(maxBytes, resize?.maxBytes ?? maxBytes),
        jpegQuality: 80,
      };
      const model = ctx.model && { ...ctx.model, inputLimits: {
        ...ctx.model.inputLimits, images: { ...ctx.model.inputLimits?.images, resize: limits },
      } };
      return base.execute(id, args, signal, update, { ...ctx, model });
    },
  } satisfies typeof base;
}
