"""Host-only review preparation, binding validation and evaluation.
Drafts deliberately contain no decisions. Never mount this tool or its receipts in
the candidate container. It never writes into the frozen ground_truth directory.
"""
import argparse
import hashlib
import json
import math
from pathlib import Path
import subprocess
import sys

ROOT = next(p for p in Path(__file__).resolve().parents if (p/"task.toml").is_file())
TESTS = ROOT / "tests"
CERTIFIED = {"03", "07", "09", "18"}
CSL = {"13", "16"}

def read(path):
    return json.loads(path.read_text(encoding="utf-8-sig"))

def digest(path):
    with path.open("rb") as handle:
        return hashlib.file_digest(handle, "sha256").hexdigest()

def files(submission):
    if not submission.is_dir() or submission.is_symlink():
        raise ValueError("Expected a regular submission directory")
    result = {}
    for path in sorted(submission.rglob("*")):
        if path.is_symlink() or not (path.is_file() or path.is_dir()):
            raise ValueError("Unexpected submission entry: " + str(path))
        if path.is_file():
            result[path.relative_to(submission).as_posix()] = digest(path)
    return result

def case_number():
    import tomllib
    metadata=tomllib.loads((ROOT/"task.toml").read_text())
    value=metadata.get("packaging",{}).get("case_number")
    if value is None:
        value=read(TESTS/"legacy_rubric.json").get("case_number")
    if value is None:
        value={"chroma_key_and_dialogue_separation":"11","community_sign_language_dubbing":"13","school_and_service_sign_dubbing":"16"}.get(ROOT.name)
    if value is None:
        raise ValueError("Task does not declare a case number")
    return str(value).zfill(2)

def truth_manifest_digest():
    for name in ("GT_FREEZE.json","gt_manifest.json"):
        path=TESTS/name
        if path.is_file():
            return digest(path)
    # Deterministic host-only identity; excludes legacy answer receipts so adding
    # a review does not mutate the reference identity.
    root=TESTS/"ground_truth"
    if not root.is_dir():
        raise ValueError("Missing host ground truth directory")
    listing={}
    for path in sorted(root.rglob("*")):
        rel=path.relative_to(root)
        if "certified_runs" in rel.parts or path.name.startswith("."):
            continue
        if path.is_symlink():
            raise ValueError("Ground truth must not contain symlinks")
        if path.is_file():
            listing[rel.as_posix()]=digest(path)
    if not listing:
        raise ValueError("Empty ground truth directory")
    return hashlib.sha256(json.dumps(listing,sort_keys=True,separators=(",",":")).encode()).hexdigest()

def binding(submission, case=None):
    case = case or case_number()
    listing = files(submission)
    checklist = digest(TESTS/"judge_prompts/checklist.json")
    if case in CERTIFIED:
        return {
            "task_id": ROOT.name,
            "submission_sha256": hashlib.sha256(json.dumps(listing, sort_keys=True, separators=(",", ":")).encode()).hexdigest(),
            "rubric_sha256": digest(TESTS/"legacy_rubric.json"),
            "evaluator_sha256": digest(TESTS/"evaluator_legacy.py"),
            "materials_manifest_sha256": digest(ROOT/"environment/materials-manifest.json"),
            "checklist_sha256": checklist,
            "ground_truth_manifest_sha256": truth_manifest_digest(),
        }
    if case in CSL:
        return {
            "sha256": {name:listing[name] for name in ("dubbed.mkv","reply.wav","segments.json")},
            "source_sha256": digest(ROOT/"environment/materials/input/source.mkv"),
            "rubric_sha256": digest(TESTS/"legacy_rubric.json"),
            "checklist_sha256": checklist,
            "truth_sha256": digest(TESTS/"ground_truth/dialogue.json"),
        }
    if case == "11":
        return {"bindings":{"submission_files":listing,"checklist_sha256":checklist}}
    return {"bindings":{"task_id":ROOT.name,"files":listing,"checklist_sha256":checklist}}

def empty_decision():
    return {"value":None,"evidence":""}

def template(submission):
    case = case_number()
    result = dict(binding(submission,case), draft=True, status="draft")
    if case in CSL:
        truth=read(TESTS/"ground_truth/dialogue.json")
        result.update(reviewers=[],segments={
            item["id"]: {
                "facts":{slot["id"]:empty_decision() for slot in item["source"]["slots"]},
                "context":empty_decision(),"intelligible":empty_decision()
            } for item in truth["segments"]
        })
        return result
    checklist=read(TESTS/"judge_prompts/checklist.json")["items"]
    result["binary_observations"]={
        item["id"]:empty_decision() for item in checklist
        if not item.get("reference_excluded")
    }
    result["reviewers"]={"A":"","B":""}
    if case in CERTIFIED:
        rubric=read(TESTS/"legacy_rubric.json")
        binary_gates={item["gate"] for item in checklist if "gate" in item}
        result["observations"]={
            item["id"]:empty_decision() for item in rubric["decision_conditions"]
            if item["id"] not in binary_gates|{"total_score"}
        }
        result["objective_measurements"]={}
        if case == "03":
            truth=read(TESTS/"ground_truth/contact.reviewed.json")
            groups={"contact":truth["visible_contact_ids"],**truth["report_review_ids"]}
            result["sports_review"]={name:{key:empty_decision() for key in keys} for name,keys in groups.items()}
        if case in {"09","18"}:
            result["objective_measurements"]={
                "voice":{"model_sha256":None,"evidence":"","consistency":None,"distinction":None,"fidelity":None},
                "technical_gates":{}
            }
    return result

def decision(row, label):
    if not isinstance(row,dict) or type(row.get("value")) is not bool or not isinstance(row.get("evidence"),str) or not row["evidence"].strip():
        raise ValueError("A real boolean decision and evidence are required: "+label)

def validate(submission, receipt):
    case=case_number()
    if receipt.get("draft",True) is not False or receipt.get("status")!="reviewed":
        raise ValueError("Draft or unreviewed receipt: complete independent review before scoring")
    expected=binding(submission,case)
    if any(receipt.get(key)!=value for key,value in expected.items()):
        raise ValueError("Receipt binding mismatch: submission, source, rubric, evaluator or ground truth changed")
    reviewers=receipt.get("reviewers")
    people=reviewers if case in CSL else [reviewers.get("A"),reviewers.get("B")] if isinstance(reviewers,dict) else []
    if len(people)<2 or any(not isinstance(x,str) or not x.strip() for x in people) or len({x.strip() for x in people})<2:
        raise ValueError("Two distinct named reviewers are required")
    skeleton=template(submission)
    if case in CSL:
        segments=receipt.get("segments",{})
        if set(segments)!=set(skeleton["segments"]):
            raise ValueError("Incomplete segment review")
        for key,expected_row in skeleton["segments"].items():
            row=segments[key]
            if set(row.get("facts",{}))!=set(expected_row["facts"]):
                raise ValueError("Incomplete semantic slots: "+key)
            for name in ("context","intelligible"):
                decision(row.get(name),key+"/"+name)
            for name,value in row["facts"].items():
                decision(value,key+"/"+name)
        return
    observations=receipt.get("binary_observations",{})
    if set(observations)!=set(skeleton["binary_observations"]):
        raise ValueError("Missing or unexpected checklist decisions")
    for key,row in observations.items():
        if (case=="09" and isinstance(row,dict) and row.get("value") is None
                and row.get("disposition")=="excused" and str(row.get("adjudication") or "").strip()
                and str(row.get("evidence") or "").strip()):
            continue
        decision(row,key)
    if case in CERTIFIED:
        observed=receipt.get("observations",{})
        if set(observed)!=set(skeleton["observations"]):
            raise ValueError("Incomplete organizer observations")
        rubric=read(TESTS/"legacy_rubric.json")
        for item in rubric["decision_conditions"]:
            key=item["id"]
            if key not in observed:
                continue
            if item["op"]=="verified":
                decision(observed[key],key)
            else:
                row=observed[key]
                if not isinstance(row,dict) or type(row.get("value")) not in (int,float) or not math.isfinite(row["value"]) or not str(row.get("evidence") or "").strip():
                    raise ValueError("Invalid numeric observation: "+key)
        if "total_score" in receipt or "component_scores" in receipt:
            raise ValueError("The evaluator computes scores; do not supply them")
        if case=="03":
            actual=receipt.get("sports_review",{})
            if set(actual)!=set(skeleton["sports_review"]):
                raise ValueError("Incomplete sports review")
            for group,ids in skeleton["sports_review"].items():
                if set(actual[group])!=set(ids):
                    raise ValueError("Incomplete sports review group: "+group)
                for key,row in actual[group].items():
                    decision(row,group+"/"+key)
        for relative,want in rubric.get("scoring",{}).get("certification_inputs",{}).items():
            if digest(TESTS/relative)!=want:
                raise ValueError("Frozen scoring asset mismatch: "+relative)

def external_receipt(path, submission):
    if path.resolve().is_relative_to(submission.resolve()):
        raise ValueError("Review receipt must be outside the submitted files")
    value=read(path)
    validate(submission,value)
    return value

def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action",choices=["prepare","check","evaluate"])
    parser.add_argument("--submission",required=True,type=Path)
    parser.add_argument("--receipt",required=True,type=Path)
    parser.add_argument("--output",type=Path)
    args=parser.parse_args()
    if args.receipt.resolve().is_relative_to(args.submission.resolve()):
        parser.error("Receipt must be outside the submission")
    if args.action=="prepare":
        if args.receipt.exists():
            parser.error("Refusing to overwrite an existing review")
        args.receipt.parent.mkdir(parents=True,exist_ok=True)
        args.receipt.write_text(json.dumps(template(args.submission),ensure_ascii=False,indent=2)+"\n")
        print("Draft created; all decisions are intentionally unanswered")
        return
    external_receipt(args.receipt,args.submission)
    if args.action=="check":
        print("Review bindings and required decisions are complete")
        return
    if args.output is None or args.output.resolve().is_relative_to(args.submission.resolve()):
        parser.error("--output must be outside the submission")
    case=case_number()
    flag="--certified-review" if case in CERTIFIED else "--review" if case in CSL else "--evidence-review" if case=="11" else "--content-review"
    raise SystemExit(subprocess.call([sys.executable,str(TESTS/"evaluator.py"),str(args.submission),"--output",str(args.output),flag,str(args.receipt)]))

if __name__=="__main__":
    try:
        main()
    except (ValueError,KeyError,OSError) as error:
        print(str(error),file=sys.stderr)
        raise SystemExit(2)
