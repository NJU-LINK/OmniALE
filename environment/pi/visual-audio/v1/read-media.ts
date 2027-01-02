import { execFile } from "node:child_process";
import { mkdtemp, open, readFile, rm, stat } from "node:fs/promises";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { promisify } from "node:util";

const run = promisify(execFile);
// Leave room for base64, prompts and tool schemas in Pi's 20 MiB Google request budget.
const maxAttachmentBytes = 8 * 1024 * 1024;
const smallerClip = "Media exceeds the attachment budget. Select a shorter time range or lower the video fps.";

export async function hasMediaHeader(path: string) {
  const handle = await open(path, "r").catch(error => {
    if (error.code !== "ENOENT") throw error;
    return undefined; // Let the native text/image reader try its alternate filename forms.
  });
  if (!handle) return false;
  try {
    const bytes = Buffer.alloc(377);
    await handle.read(bytes, 0, bytes.length, 0);
    const head = bytes.toString("latin1");
    return (bytes[0] === 0x47 && bytes[188] === 0x47 && bytes[376] === 0x47)
      || ["ID3", "OggS", "fLaC", "\x1a\x45\xdf\xa3"].some(prefix => head.startsWith(prefix))
      || ["ftyp", "moov"].includes(head.slice(4, 8))
      || ["WAVE", "AVI ", "AIFF", "AIFC"].includes(head.slice(8, 12));
  } finally {
    await handle.close();
  }
}

const audioFormats: Record<string, [string, string]> = {
  wav: ["wav", "audio/wav"], mp3: ["mp3", "audio/mpeg"], flac: ["flac", "audio/flac"],
  ogg: ["ogg", "audio/ogg"], aac: ["adts", "audio/aac"], aiff: ["aiff", "audio/aiff"],
  mov: ["mp4", "audio/mp4"], matroska: ["webm", "audio/webm"],
};

type Options = { start_seconds?: number; end_seconds?: number; fps?: number };

export async function prepareMedia(path: string, options: Options, signal?: AbortSignal) {
  const probe = await run("ffprobe", ["-v", "error", "-show_streams", "-show_format", "-of", "json", path], { signal });
  const { streams, format }: {
    streams: { index: number; codec_type: string; codec_name: string; avg_frame_rate: string;
      disposition?: { attached_pic?: number } }[];
    format: { format_name: string; duration?: string };
  } = JSON.parse(probe.stdout);
  const video = streams.find(s => s.codec_type === "video" && !s.disposition?.attached_pic);
  const audio = streams.find(s => s.codec_type === "audio");
  const formatName = format.format_name.split(",")[0];
  if ((!video && !audio) || /image2|_pipe$|^gif$/.test(formatName)) throw new Error("Expected an audio or video file.");
  if (!video && options.fps !== undefined) throw new Error("fps applies to video.");
  const start = options.start_seconds ?? 0;
  const duration = Number(format.duration);
  const end = options.end_seconds ?? duration;
  if (!(start >= 0 && end > start && Number.isFinite(end)) || (duration > 0 && end > duration + 0.001)) {
    throw new Error(`Invalid media time range. File duration: ${format.duration} seconds.`);
  }
  const range = options.start_seconds !== undefined || options.end_seconds !== undefined;
  const audioFormat = audioFormats[formatName];
  if (!video && !audioFormat) throw new Error(`Unsupported audio container: ${formatName}`);
  if (!video && !range) {
    if ((await stat(path)).size > maxAttachmentBytes) throw new Error(smallerClip);
    return { bytes: await readFile(path, { signal }), mime: audioFormat[1], start, end };
  }

  const dir = await mkdtemp(join(tmpdir(), "pi-read-"));
  try {
    const out = join(dir, "clip");
    const args = ["-nostdin", "-loglevel", "error", "-y", "-ss", String(start), "-i", path, "-t", String(end - start)];
    let fps: number | undefined;
    let mime: string;
    let muxer: string;
    if (video) {
      const [num, den] = video.avg_frame_rate.split("/").map(Number);
      const sourceRate = num / den;
      fps = Math.min(options.fps ?? 1, sourceRate > 0 ? sourceRate : Infinity);
      if (!(fps > 0 && Number.isFinite(fps))) throw new Error("fps must be a finite positive number.");
      // Evaluate after FFmpeg autorotation, keeping dimensions even for yuv420p.
      const scale = "min(1,1280/max(iw,ih))";
      const filter = `fps=${fps}:round=up,scale='max(2,2*trunc(iw*${scale}/2))':'max(2,2*trunc(ih*${scale}/2))'`;
      args.push("-map", `0:${video.index}`, "-vf", filter, "-c:v", "libx264", "-crf", "23", "-pix_fmt", "yuv420p");
      if (audio) args.push("-map", `0:${audio.index}`, "-c:a", "copy");
      muxer = audio?.codec_name.startsWith("pcm_") ? "mov" : "mp4";
      mime = muxer === "mov" ? "video/quicktime" : "video/mp4";
    } else {
      [muxer, mime] = audioFormat;
      args.push("-map", `0:${audio.index}`, "-c:a", "copy");
    }
    // FFmpeg may finish successfully at -fs. Reject that partial output.
    await run("ffmpeg", [...args, "-fs", String(maxAttachmentBytes + 65536), "-f", muxer, out],
      { signal, timeout: 120000 });
    if ((await stat(out)).size > maxAttachmentBytes) throw new Error(smallerClip);
    return { bytes: await readFile(out, { signal }), mime, start, end, fps };
  } finally {
    await rm(dir, { recursive: true, force: true });
  }
}
