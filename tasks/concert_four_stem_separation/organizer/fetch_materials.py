"""Organizer-only reconstruction of the frozen excerpt from the publisher file."""
import argparse
import hashlib
import json
import subprocess
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def digest(path):
    with path.open('rb') as f:
        return hashlib.file_digest(f, 'sha256').hexdigest()


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--source', type=Path, help='Use the exact original 720p file offline')
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    record = json.loads((ROOT/'organizer/sources.json').read_text())
    expected = record['input_sha256']
    args.output.parent.mkdir(exist_ok=True, parents=True)
    if args.output.exists():
        if digest(args.output) != expected:
            raise ValueError('Destination exists with a different SHA-256')
        print('Verified cached input', expected)
        return
    with tempfile.TemporaryDirectory(dir=args.output.parent) as scratch:
        source = args.source
        if source is None:
            source = Path(scratch)/'source.mp4'
            subprocess.run(['curl','--proto','=https','--proto-redir','=https','-fsSL',
                            '--retry','2','--max-time','450',record['file_url'],'-o',str(source)],check=True)
        if digest(source) != record['source_sha256']:
            raise ValueError('Unrecognized upstream bytes. Check the original 720p file.')
        excerpt = Path(scratch)/'excerpt.mp4'
        subprocess.run(['ffmpeg','-nostdin','-v','error','-threads','2','-ss','121',
                        '-i',str(source),'-t','30','-map','0:v:0','-map','0:a:0',
                        '-c:v','libx264','-threads','2','-crf','20','-preset','veryfast',
                        '-pix_fmt','yuv420p','-c:a','aac','-b:a','192k','-ar','48000','-ac','2',
                        '-map_metadata','-1','-map_chapters','-1','-movflags','+faststart',
                        '-fflags','+bitexact',str(excerpt)],check=True,timeout=300)
        actual = digest(excerpt)
        print('Rebuilt SHA-256',actual)
        if actual != expected:
            raise ValueError('Rebuild differs. Use the recorded FFmpeg build or matching authorized cache.')
        excerpt.replace(args.output)


if __name__ == '__main__':
    main()
