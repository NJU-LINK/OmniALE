import { getAgentDir } from "@earendil-works/pi-coding-agent";
import type { Api, Model } from "@earendil-works/pi-ai";
import type { GenerateContentParameters, Part } from "@google/genai";
import { randomUUID } from "node:crypto";
import { mkdir, readFile, stat, writeFile } from "node:fs/promises";
import { join } from "node:path";
import type { prepareMedia } from "./read-media.ts";

const marker = /^Read media \[([0-9a-f-]{36})\] (audio\/[a-z0-9.+-]+|video\/[a-z0-9.+-]+) /;
const directory = () => join(getAgentDir(), "media");

export async function saveAttachment(media: Awaited<ReturnType<typeof prepareMedia>>) {
  const id = randomUUID();
  await mkdir(directory(), { recursive: true });
  await writeFile(join(directory(), id), media.bytes, { flag: "wx" });
  const fps = media.fps === undefined ? "" : ` at ${media.fps} fps`;
  const text = `Read media [${id}] ${media.mime} ${media.start}–${media.end}s${fps} (${media.bytes.length} bytes)`;
  return { content: [{ type: "text" as const, text }], details: { attachment: id, fps: media.fps }, structuredContent: text };
}

export async function attachMedia(payload: unknown, model?: Model<Api>) {
  if (model?.api !== "google-generative-ai") return;
  const request = payload as GenerateContentParameters;
  if (!Array.isArray(request.contents)) return;
  const contents = request.contents as { parts?: Part[] }[];
  const budget = model.inputLimits?.maxRequestBytes ?? 20 * 1024 * 1024;
  let remaining = budget - Buffer.byteLength(JSON.stringify(request)) - 1024;
  // Expand the newest clips first. Keep function responses grouped for parallel calls.
  for (const turn of [...contents].reverse()) {
    const attachments: Part[] = [];
    for (const part of [...(turn.parts ?? [])].reverse()) {
      const result = part.functionResponse;
      if (result?.name !== "read" || typeof result.response?.output !== "string") continue;
      const match = marker.exec(result.response.output);
      if (!match) continue;
      const [, id, mimeType] = match;
      const file = join(directory(), id);
      const size = await stat(file).catch(error => {
        if (error.code !== "ENOENT") throw error;
        return undefined;
      });
      if (!size) {
        result.response.output += " [Saved attachment missing. Read the file again.]";
        continue;
      }
      const cost = 4 * Math.ceil(size.size / 3) + 512;
      if (cost > remaining) {
        result.response.output += " [Attachment omitted for request size. Select a shorter time range.]";
        continue;
      }
      remaining -= cost;
      const fps = result.response.output.match(/ at ([\d.e+-]+) fps /)?.[1];
      attachments.unshift({ text: `Attachment for read [${id}]` }, {
        inlineData: { mimeType, data: await readFile(file, "base64") },
        ...(fps && { videoMetadata: { fps: Number(fps) } }),
      });
    }
    turn.parts?.push(...attachments);
  }
  return request;
}
