"""Produce a source-free replay receipt bound to every submitted file and directory."""
import argparse
import json
import os
from pathlib import Path
import shutil
import signal
import subprocess
import sys
import tempfile
import uuid

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tests"))
from replay_binding import REPLAY_POLICY, project_binding, sha256_file

def run(command, timeout, log):
    with log.open("wb") as stream:
        process = subprocess.Popen(command, stdout=stream, stderr=subprocess.STDOUT, start_new_session=True)
        try:
            return process.wait(timeout=timeout)
        except subprocess.TimeoutExpired:
            os.killpg(process.pid, signal.SIGKILL)
            process.wait()
            raise

def validate_replayed_media(path, backend):
    """Verify that replay produced decodable picture and sound streams."""
    dec = subprocess.run(
        ["ffmpeg", "-nostdin", "-v", "error", "-xerror",
         "-abort_on", "empty_output_stream", "-threads", "2", "-i", str(path),
         "-map", "0:v:0", "-map", "0:a:0", "-f", "null", "-"],
        capture_output=True, text=True, timeout=600,
    )
    if replay_exit_is_infrastructure(dec.returncode, backend):
        raise RuntimeError("Host interrupted replay media validation")
    if dec.returncode:
        return {"binding_ok": False, "reason": "Replay output lacks decodable picture or sound",
                "decoder_stderr": dec.stderr[-1200:]}
    return {"binding_ok": True, "method": "Full decode of replay picture and sound"}


def replay_exit_is_infrastructure(exit_code, backend):
    return exit_code < 0 or exit_code in (137,143) or (backend == "docker" and exit_code == 125)

def sandbox_command(args, code, scratch, command, name):
    environment = {"PATH":"/usr/local/bin:/usr/bin:/bin", "LD_LIBRARY_PATH":"/usr/local/lib",
                   "LANG":"C.UTF-8", "PYTHONDONTWRITEBYTECODE":"1", "OPENBLAS_NUM_THREADS":"1",
                   "OMP_NUM_THREADS":"2", "TMPDIR":"/scratch", "HOME":"/scratch"}
    if args.backend == "docker":
        # Use the same interpreter and libraries as the candidate image.
        environment.pop("PATH")
        environment.pop("LD_LIBRARY_PATH")
        cmd = ["docker", "run", "--rm", "--name", name, "--network=none", "--read-only", "--cap-drop=ALL",
               "--security-opt=no-new-privileges", "--mount", "type=bind,src="+str(code)+",dst=/code,readonly",
               "--mount", "type=bind,src="+str(scratch)+",dst=/scratch", "--tmpfs", "/tmp", "-w", "/code"]
        if args.tts:
            cmd += ["--mount", "type=bind,src="+str(args.tts.resolve())+",dst=/tts,readonly"]
        for key,value in environment.items(): cmd += ["-e", key+"="+value]
        return cmd + [args.image, *command]
    if not args.bwrap:
        raise ValueError("--bwrap is required for the bwrap backend")
    cmd = [str(args.bwrap.resolve()), "--unshare-all", "--die-with-parent", "--cap-drop", "ALL", "--clearenv",
           "--ro-bind", "/usr", "/usr", "--symlink", "usr/bin", "/bin", "--symlink", "usr/lib", "/lib",
           "--symlink", "usr/lib64", "/lib64", "--dev", "/dev"]
    for item in ("alternatives", "fonts", "ld.so.cache"):
        cmd += ["--ro-bind-try", "/etc/"+item, "/etc/"+item]
    cmd += ["--ro-bind", str(code), "/code", "--bind", str(scratch), "/scratch", "--tmpfs", "/tmp"]
    if args.tts: cmd += ["--ro-bind", str(args.tts.resolve()), "/tts"]
    for key,value in environment.items(): cmd += ["--setenv",key,value]
    cmd += ["--chdir","/code","--",*command]
    if os.geteuid() == 0:
        cmd = ["setpriv", "--reuid=10003", "--regid=10003", "--clear-groups", *cmd]
    return cmd

def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--submission",required=True,type=Path)
    parser.add_argument("--receipt",required=True,type=Path)
    parser.add_argument("--work",required=True,type=Path)
    parser.add_argument("--backend",choices=("bwrap","docker"),default="docker")
    parser.add_argument("--image",default="omniale:v1.0")
    parser.add_argument("--bwrap",type=Path)
    parser.add_argument("--tts",type=Path)
    parser.add_argument("--timeout",type=int,default=18000)
    args=parser.parse_args()
    submission=args.submission.resolve()
    if args.receipt.resolve().is_relative_to(submission) or args.work.resolve().is_relative_to(submission):
        parser.error("Receipt and work directory must be outside the submitted project")
    if args.receipt.exists(): parser.error("Refusing to overwrite an existing replay receipt")
    args.work.mkdir(parents=True,exist_ok=True)
    receipt={"schema_version":3,"replay_policy":REPLAY_POLICY,"status":"infrastructure_error","score":None,"binding_ok":None,
             "source_mounted":False,"network":False,"backend":args.backend,
             "formal_docker_validation":False}
    name="omniale-replay-"+uuid.uuid4().hex[:12]
    try:
        initial=project_binding(submission)
        receipt.update(initial,submission_sha256=sha256_file(submission/"final.mp4"))
        with tempfile.TemporaryDirectory(prefix="replay-",dir=args.work) as folder:
            base=Path(folder);base.chmod(0o755)
            code=base/"project";shutil.copytree(submission,code)
            if project_binding(code) != initial: raise RuntimeError("Snapshot differs from the original submission")
            # Submitted final.mp4 is bound but deliberately absent from the replay sandbox.
            original=base/"submitted-final.mp4"
            (code/"final.mp4").rename(original)
            for path in [code,*code.rglob("*")]:
                path.chmod(0o755 if path.is_dir() or path.stat().st_mode & 0o111 else 0o644)
            scratch=base/"scratch";scratch.mkdir(mode=0o777);scratch.chmod(0o777)
            # The unified Docker image does not ship the native host toolchain.
            tools = ["ffmpeg", "ffprobe"]
            if args.backend == "bwrap":
                tools.extend(["cc", "g++"])
            checks = ["test ! -e /workspace/materials/source.mp4", "test ! -e /code/final.mp4"]
            checks.extend("command -v " + tool for tool in tools)
            checks.append("python3 -c 'import numpy,PIL,scipy,cv2'")
            preflight = ["bash", "-c", " && ".join(checks)]
            command=sandbox_command(args,code,scratch,preflight,name+"-preflight")
            if run(command,90,args.work/"preflight.log") != 0:
                raise RuntimeError("Isolated runtime preflight failed; see preflight.log")
            command=sandbox_command(args,code,scratch,["bash","render.sh","/scratch/final.mp4","/scratch"],name)
            exit_code=run(command,args.timeout,args.work/"render.log")
            receipt["renderer_exit_code"]=exit_code
            if replay_exit_is_infrastructure(exit_code,args.backend):
                raise RuntimeError("Isolated renderer interrupted by host signal or container runtime failure: "+str(exit_code))
            if project_binding(submission) != initial: raise RuntimeError("Submission changed during isolated replay")
            replay=scratch/"final.mp4"
            if exit_code != 0 or not replay.is_file() or replay.stat().st_size == 0:
                receipt.update(status="completed",binding_ok=False,reason="Submitted renderer failed or produced no final.mp4")
            else:
                receipt.update(validate_replayed_media(replay,args.backend),replay_sha256=sha256_file(replay),status="completed")
            if project_binding(submission) != initial: raise RuntimeError("Submission changed during replay media validation")
    except (OSError, ValueError, RuntimeError, subprocess.SubprocessError) as exc:
        receipt.update(status="infrastructure_error",score=None,binding_ok=None,error=str(exc))
    finally:
        if args.backend=="docker":
            try: subprocess.run(["docker","rm","-f",name,name+"-preflight"],stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,timeout=15)
            except (OSError,subprocess.SubprocessError):pass
    receipt["formal_docker_validation"] = args.backend=="docker" and receipt["status"]=="completed" and receipt["binding_ok"] is True
    args.receipt.parent.mkdir(parents=True,exist_ok=True)
    args.receipt.write_text(json.dumps(receipt,ensure_ascii=False,indent=2,allow_nan=False)+"\n")
    print(json.dumps({k:receipt.get(k) for k in ("status","binding_ok","backend","error")}))
    return 0 if receipt["status"]=="completed" else 2

if __name__=="__main__": raise SystemExit(main())
