"""Restore an authorized, already prepared input. No network access or transcoding."""
import argparse,hashlib,json,shutil
from pathlib import Path
def digest(path):
 with path.open('rb') as f:return hashlib.file_digest(f,'sha256').hexdigest()
def main():
 parser=argparse.ArgumentParser(description=__doc__);parser.add_argument('authorized_file',type=Path);parser.add_argument('destination',type=Path);args=parser.parse_args()
 meta=json.loads(Path(__file__).with_name('restore.json').read_text());key=digest(args.authorized_file)
 if key not in [meta['before'],meta['after']]:parser.error('Input hash mismatch. Use the registered prepared file.')
 args.destination.parent.mkdir(exist_ok=True,parents=True)
 with args.authorized_file.open('rb') as src,args.destination.open('xb') as dst:
  shutil.copyfileobj(src,dst,4194304)
  if key==meta['before']:
   dst.seek(meta['offset']);dst.write(b'free'+bytes(len(bytes.fromhex(meta['original_hex']))-4))
 if digest(args.destination)!=meta['after']:raise RuntimeError('Restoration failed; do not issue this file.')
 print(meta['after'])
if __name__=='__main__':main()
