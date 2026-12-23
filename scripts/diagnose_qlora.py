"""Read-only audit of the frozen pilot. No model, database or benchmark imports."""
import argparse
import hashlib
import json
import os
import re
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PILOT = Path("pilot-runs/qwen3-4b-qlora-v1.1")
DATA = "synthetic-refund-sft-v1.1"
COMPARISON = "77e58e3c478aa91abfb5eca580c7d988a547113545da6a3400e8eb7c7c97fd84"
WEIGHTS = "e2c94680dbb1b5b0fb61fee5a4df1d144ae78c8ce9b7217db21f5d526b778e1b"
REVISION = "1cfa9a7208912126459214e8b04321603b3df60c"
EXPORTS = {
    "train": "ca35fde09cd5d0298e7e449b04a68437962f342775a3a4ed525abb9b45a53b27",
    "validation": "e3f2f53f9f270f5d4c8b0500090e394e91c7d3e63d3562e3fa245a07f62cc927",
}
# Raw digests of the saved run. The tokenizer is local only, with no custom code.
FILES = {
    "comparison.json": COMPARISON,
    "settings.json": "7b1b5b9115c3165b944d7daa0589a002babe0197b492a73dbc553fe427555de4",
    "training.json": "33a3b032d6b4af7a1e041e6ea1c43ade154961dcb88881e8d30630c9ba11c0e1",
    "adapter/adapter_model.safetensors": WEIGHTS,
    "tokenizer/tokenizer_config.json": "b2a0d89cf5c89d5d844c56d82e9c3731f862d720a6ce221c31955b628960cde7",
    "tokenizer/tokenizer.json": "aeb13307a71acd8fe81861d94ad54ab689df773318809eed3cbe794b4492dae4",
    "tokenizer/chat_template.jinja": "51fa65c79bb57f058dc7ef8734884bd325fe9d45bb03a61bfef59785d3bc2da9",
    "tokenizer/special_tokens_map.json": "57255613bbe23c9497211ca68561ff429a51e871dbaf5a59998fa4c8f7fe168a",
    "tokenizer/added_tokens.json": "79f6ec6fcc423d3a82bfac8b9033b1daac7b7bce06a5f5f441637b480cc605de",
    "tokenizer/merges.txt": "8831e4f1a044471340f7c0a83d7bd71306a5b867e95fd870f74d0c5308a904d5",
    "tokenizer/vocab.json": "ca10d7e9fb3ed18575dd1e277a2579c16d108e32f27439684afa0e10b1440910",
}


def digest(raw):
    return hashlib.sha256(raw).hexdigest()


def require(condition):
    if not condition:
        raise ValueError("Unexpected pilot evidence")


def exports(root):
    records, hashes = {}, {}
    for split, expected in EXPORTS.items():
        raw = (root / "data" / DATA / f"{DATA}-{split}.jsonl").read_bytes()
        canonical = raw.replace(b"\r\n", b"\n")
        require(digest(canonical) == expected)
        records[split] = [json.loads(line) for line in canonical.splitlines()]
        hashes[split] = {"raw": digest(raw), "lf": expected, "exact": raw == canonical}
    return records, hashes


def inspect_training(records):
    turns, after_list = Counter(), Counter()
    for row in records["train"]:
        messages = row["messages"]
        for i, msg in enumerate(messages):
            if msg["role"] != "assistant":
                continue
            name = (msg["tool_calls"][0]["function"]["name"] if "tool_calls" in msg
                    else "final_" + json.loads(msg["content"])["decision"])
            turns[name] += 1
            if i >= 2 and messages[i-1]["role"] == "tool" and messages[i-1]["tool_call_id"] == "list-1":
                after_list[name] += 1
    cues = {}
    for split, rows in records.items():
        counts = Counter()
        for row in rows:
            request = row["messages"][1]["content"].lower()
            count = len(re.findall(r"\b[0-9a-f]{8}-(?:[0-9a-f]{4}-){3}[0-9a-f]{12}\b", request))
            counts[(row["template"], count, "later" in request)] += 1
        cues[split] = [{"template": k, "uuid_count": n, "says_later": later, "cases": v}
                       for (k, n, later), v in counts.items()]
    return {"turns": turns, "after_list": after_list, "request_cues": cues}


def project(row):
    # Only allowlisted facts. No generated text, arguments, prompts, error strings or device data.
    errors = {None: None, "Backend rejected the tool request (HTTP 409).": "blocked",
              "Model mixed tool calls with unexpected text.": "format"}
    require(row["tools"] in (["list_payments"], ["list_payments", "propose_refund"]))
    return {"passed": row["passed"], "attempted": "propose_refund" in row["tools"],
            "issue": errors[row["error"]], "valid_decision": not row["invalid_decision"],
            "false_proposal": row["false_proposal"], "truncated": row["truncation"],
            "refunds": row["new_refunds"]}


def archive(report, validation):
    """A reproducible, minimal derivative for installations without private run files."""
    require(report["adapter_sha256"] == WEIGHTS and report["configuration"]["revision"] == REVISION)
    arms = {}
    for name in ("base", "tuned"):
        rows = report["results"][name]
        arms[name] = {r["scenario_id"]: r for r in rows}
        require(len(arms[name]) == len(rows) == len(validation) == 20)
    pairs = []
    for row in validation:
        case = row["scenario_id"]
        family = row["family"]
        pair = {"case": case, "family": family}
        for name, by_id in arms.items():
            arm = by_id[case]
            require(arm["family"] == family and arm["positive"] == (family == "eligible_duplicate"))
            pair[name] = project(arm)
        pairs.append(pair)
    for key, before in (("fail_to_pass", False), ("pass_to_fail", True)):
        require(sorted(report[key]) == sorted(p["case"] for p in pairs if p["base"]["passed"] == before
                                             and p["tuned"]["passed"] != before))
    return {"version": 1, "source_sha256": COMPARISON, "revision": REVISION, "adapter_sha256": WEIGHTS,
            "prompt_sha256": report["runtime"]["instructions_sha256"], "pairs": pairs}


def token_audit(root, records, report):
    # Optional, CPU-only. Never call pilot.tokenizer(), which may access the Hub.
    os.environ.update(HF_HUB_OFFLINE="1", TRANSFORMERS_OFFLINE="1", TOKENIZERS_PARALLELISM="false")
    from transformers import AutoTokenizer
    from training.pilot import INSTRUCTIONS, TOOLS_CHAT, encode_turns, pad_examples

    require(digest(INSTRUCTIONS.encode()) == report["runtime"]["instructions_sha256"])
    require(digest(json.dumps(TOOLS_CHAT, sort_keys=True).encode()) == report["runtime"]["tools_sha256"])
    require(report["runtime"]["enable_thinking"] is False)
    tok = AutoTokenizer.from_pretrained(root / PILOT / "tokenizer", local_files_only=True,
                                       trust_remote_code=False, use_fast=True)
    counts, items = Counter(), []
    for record in records:
        for example in encode_turns(tok, record):
            labels, ids = example["labels"], example["input_ids"]
            first = next(i for i, value in enumerate(labels) if value != -100)
            prefix, target = example["masked_prefix"], example["target"]
            require(ids[:first] == tok(prefix, add_special_tokens=False)["input_ids"])
            require(ids[first:] == labels[first:] and tok.decode(labels[first:]) == target)
            require(tok.eos_token_id in labels[first:] and target.endswith("<|im_end|>\n"))
            if example["kind"] == "tool_call":
                match = re.fullmatch(r"<tool_call>\s*(.*?)\s*</tool_call><\|im_end\|>\n", target, re.S)
                if match is None:
                    raise ValueError("Unexpected pilot tool call format")
                call = json.loads(match.group(1))
                action = call["name"]
                require(isinstance(call["arguments"], dict))
            else:
                action = "final_" + json.loads(target.removesuffix("<|im_end|>\n"))["decision"]
            counts[action] += len(ids) - first
            items.append(example)
    padded = pad_examples(items, tok.pad_token_id)
    for i, item in enumerate(items):
        n = len(item["labels"])
        require(all(v == -100 for v in padded["labels"][i][n:]))
        require(all(v == 0 for v in padded["attention_mask"][i][n:]))
    return {"supervised_tokens": counts, "turns_checked": len(items),
            "longest_input": max(len(e["labels"]) for e in items), "thinking": False}


def inspect(root, tokens=False):
    records, hashes = exports(root)
    findings = {"exports": hashes, **inspect_training(records), "artifacts": {}}
    saved = {}
    for name, expected in FILES.items():
        path = root / PILOT / name
        if not path.is_file():
            findings["artifacts"][name] = "unavailable"
            continue
        raw = path.read_bytes()
        require(digest(raw) == expected)
        findings["artifacts"][name] = "verified"
        if "/" not in name:
            saved[name] = json.loads(raw)
    report = saved.get("comparison.json")
    if not report:
        findings["comparison"] = "unavailable"
        return findings, None
    settings = report["qlora_settings"]
    for name in ("pilot", "qlora"):
        source = json.loads((root / "training" / f"{name}_config.json").read_bytes())
        require(source == settings["base" if name == "pilot" else "qlora"])
    require(settings["base"] == report["configuration"])
    if "settings.json" in saved:
        require(settings["base"] == saved["settings.json"]["base"])
        require(settings["qlora"] == saved["settings.json"]["qlora"])
    snapshot = archive(report, records["validation"])
    findings["eligible"] = [
        {"case": p["case"], "first_divergent_recorded_action": "propose_refund only in base"
         if p["base"]["attempted"] and not p["tuned"]["attempted"] else "not recorded",
         "decision_valid": [p["base"]["valid_decision"], p["tuned"]["valid_decision"]],
         "list_payload_equivalence": "not recorded", "tool_arguments": "not recorded",
         "final_text": "not recorded"}
        for p in snapshot["pairs"] if p["family"] == "eligible_duplicate"]
    if tokens:
        require(all(findings["artifacts"][k] == "verified" for k in FILES if k.startswith("tokenizer/")))
        findings["tokens"] = token_audit(root, records["train"], report)
    archive_path = root / "data/evaluations/qlora-v1.1.json"
    findings["archive"] = "unavailable"
    if archive_path.is_file():
        require(json.loads(archive_path.read_bytes()) == snapshot)
        findings["archive"] = "verified"
    return findings, snapshot


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--tokens", action="store_true", help="Use the separate offline tokenizer environment")
    parser.add_argument("--archive", action="store_true", help="Print only the sanitized derivative to stdout")
    args = parser.parse_args()
    try:
        findings, snapshot = inspect(ROOT, args.tokens)
        if args.archive:
            require(snapshot)
            print(json.dumps(snapshot, indent=2))
        else:
            print(json.dumps(findings, indent=2))
    except Exception:
        raise SystemExit("Pilot evidence check failed. Check the frozen hashes, local artifacts and environment.") from None


if __name__ == "__main__":
    main()
