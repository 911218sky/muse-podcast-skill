#!/usr/bin/env python3
"""Rule-based pre-annotation for novel podcast TTS (token-saving).

Splits source into narration/dialogue units, attributes speakers with
deterministic rules (speech tags, registry aliases, single-character
context, turn-taking), marks rest uncertain for LLM judgement.
LLM only receives uncertain units + compact context, returns
unit->label map; this script applies it.

Usage:
  pre_annotate.py SRC.txt REGISTRY.json [--out script.txt]
                  [--uncertain uncertain.json] [--apply map.json]
  pre_annotate.py --eval SRC_DIR GOLD_DIR REGISTRY.json --range 92-111
"""
import argparse, json, re, sys
from pathlib import Path

SPEECH_VERBS = ("说道|说|道|问道|问|喊道|喊|叫道|叫|笑道|笑|冷笑道|冷笑|沉声道|沉声|"
    "开口道|开口|嘀咕道|嘀咕|怒吼道|怒吼|吼道|吼|低声道|低声|轻声道|轻声|"
    "喃喃道|喃喃|回答道|回答|答道|答|提醒道|提醒|补充道|补充|解释道|解释|"
    "叹道|叹|骂道|骂|喝道|喝|嚷道|嚷|自语|心想|暗道|想道|念道|读道|"
    "吩咐道|吩咐|命令道|命令|劝道|劝|安慰道|安慰|催促道|催促|打断道|打断|"
    "插话道|插话|接话道|接话|反问道|反问|追问道|追问|质问道|质问|呢喃道|呢喃|"
    "苦笑道|苦笑|无奈道|无奈|平静道|淡淡道|淡淡说|严肃道|认真道|缓缓道|"
    "急忙道|连忙道|慌忙道|惊呼道|惊呼|尖叫道|尖叫|哭道|哽咽道|哽咽|"
    "颤声道|颤声|咬牙道|咬牙|冷哼道|冷哼|哼道|嗤笑道|嗤笑|嘲讽道|嘲讽|"
    "抱怨道|抱怨|嘟囔道|嘟囔|念叨|出声道|出声|发话|表态道|表态")
QUOTE_RE = re.compile(r'["“]([^"”]*)["”]')

def load_registry(path):
    d = json.load(open(path, encoding="utf-8"))
    chars = []
    for c in d.get("characters", []):
        voice = c.get("voice", "narrator")
        label = {"male": "男角", "female": "女角", "narrator": "旁白"}.get(voice, voice)
        chars.append({"name": c["name"], "names": [c["name"]] + c.get("aliases", []),
                      "gender": c.get("gender", "unknown"), "label": label})
    return chars

def split_units(text):
    units = []
    for para in text.split("\n"):
        para = para.strip()
        if not para:
            continue
        pos = 0
        for m in QUOTE_RE.finditer(para):
            if m.start() > pos:
                units.append(["narr", para[pos:m.start()]])
            if m.group(1).strip():
                units.append(["dial", m.group(1)])
            pos = m.end()
        if pos < len(para):
            units.append(["narr", para[pos:]])
    merged = []
    for k, t in units:
        if merged and k == "narr" and merged[-1][0] == "narr":
            merged[-1][1] += t
        else:
            merged.append([k, t])
    return merged

def find_tag(narr, chars, side):
    # strict position: tag-after must begin the narration chunk;
    # tag-before must end it (otherwise it belongs to previous dialogue)
    best = None
    for c in chars:
        for nm in c["names"]:
            if side == "after":
                pat = r"^[^，。！？]{0,6}?" + re.escape(nm) + r"[^，。！？]{0,10}?(?:" + SPEECH_VERBS + r")"
                m = re.search(pat, narr[:50])
                if m and (best is None or m.start() < best[0]):
                    best = (m.start(), c)
            else:
                pat = re.escape(nm) + r"[^，。！？]{0,10}?(?:" + SPEECH_VERBS + r")[：:]?\s*$"
                m = re.search(pat, narr[-50:])
                if m and (best is None or m.start() > best[0]):
                    best = (m.start(), c)
                if re.search(re.escape(nm) + r"[：:]\s*$", narr[-20:]):
                    best = (999, c)
    return best[1] if best else None

def mentioned(narr, chars):
    return [c for c in chars if any(nm in narr for nm in c["names"])]

def annotate(text, chars):
    units = split_units(text)
    results = []
    last_speaker = None
    recent = []
    for i, (kind, t) in enumerate(units):
        if kind == "narr":
            results.append({"kind": kind, "text": t, "label": "旁白",
                            "certain": True, "reason": "narration"})
            continue
        prev = units[i-1][1] if i > 0 and units[i-1][0] == "narr" else ""
        nxt = units[i+1][1] if i+1 < len(units) and units[i+1][0] == "narr" else ""
        speaker, reason = None, ""
        speaker = find_tag(nxt, chars, "after")
        if speaker:
            reason = "tag-after"
        if not speaker:
            speaker = find_tag(prev, chars, "before")
            if speaker:
                reason = "tag-before"
        if not speaker:
            m = re.search(r"(他|她)[^，。！？]{0,8}?(?:" + SPEECH_VERBS + r")", nxt[:40]) or \
                re.search(r"(他|她)[^，。！？]{0,8}?(?:" + SPEECH_VERBS + r")\s*$", prev[-40:])
            if m:
                g = "male" if m.group(1) == "他" else "female"
                cands = [c for c in mentioned(prev + nxt, chars) if c["gender"] == g]
                if len(cands) == 1:
                    speaker, reason = cands[0], "pronoun-tag-single"
        if not speaker:
            cands = mentioned(prev, chars)
            if len(cands) == 1 and len(prev) < 120:
                speaker, reason = cands[0], "single-mention-before"
        if not speaker:
            cands = mentioned(nxt[:80], chars)
            if len(cands) == 1:
                speaker, reason = cands[0], "single-mention-after"
        if not speaker and len(recent) >= 2 and recent[-1]["name"] != recent[-2]["name"]:
            speaker, reason = recent[-2], "turn-taking"
        if not speaker and last_speaker and len(prev) < 40 and not mentioned(prev, chars):
            speaker, reason = last_speaker, "continuation"
        if speaker:
            certain = reason in ("tag-after", "tag-before", "pronoun-tag-single")
            results.append({"kind": kind, "text": t, "label": speaker["label"],
                            "certain": certain, "reason": reason,
                            "speaker": speaker["name"]})
            last_speaker = speaker
            recent.append(speaker)
        else:
            results.append({"kind": kind, "text": t, "label": None,
                            "certain": False, "reason": "uncertain"})
    return results

def render(results, apply_map=None):
    lines = []
    for i, r in enumerate(results):
        label = r["label"]
        if apply_map and str(i) in apply_map:
            label = apply_map[str(i)]
        if label is None:
            label = "旁白"
        text = re.sub(r"[【】\[\]]", "", r["text"]).strip(" ，,")
        if text:
            lines.append([label, text])
    merged = []
    for lab, txt in lines:
        if merged and merged[-1][0] == lab:
            merged[-1][1] += " " + txt
        else:
            merged.append([lab, txt])
    return "\n".join(f"{a}: {b}" for a, b in merged) + "\n"

def uncertain_payload(results):
    out = []
    for i, r in enumerate(results):
        if r["certain"]:
            continue
        ctx = []
        if i > 0:
            ctx.append(results[i-1]["text"][-30:])
        if i+1 < len(results):
            ctx.append(results[i+1]["text"][:30])
        out.append({"unit": i, "dialogue": r["text"], "context": ctx,
                    "rule_guess": r["label"]})
    return out

def llm_prompt(results):
    """Compact TSV for LLM: unit<TAB>prev30<TAB>dialogue<TAB>next30<TAB>guess.
    LLM replies unit<TAB>label lines only."""
    lines = []
    for item in uncertain_payload(results):
        ctx = item["context"]
        prev = ctx[0] if ctx else ""
        nxt = ctx[1] if len(ctx) > 1 else ""
        lines.append("\t".join([str(item["unit"]), prev.replace("\n", " "),
                                 item["dialogue"].replace("\n", " "),
                                 nxt.replace("\n", " "),
                                 item["rule_guess"] or ""]))
    return "\n".join(lines)

def norm(s):
    return re.sub(r"[^0-9A-Za-z\u4e00-\u9fff]", "", s)

def evaluate(src_dir, gold_dir, chars, lo, hi):
    tot = cert = cert_ok = unc = dial = dial_ok = 0
    src_chars = gold_chars = 0
    reasons = {}
    for n in range(lo, hi + 1):
        src = Path(src_dir, f"seg{n:03d}.txt").read_text(encoding="utf-8")
        gold = []
        for ln in Path(gold_dir, f"seg{n:03d}.txt").read_text(encoding="utf-8").splitlines():
            if ": " in ln:
                lab, txt = ln.split(": ", 1)
                gold.append((lab, norm(txt)))
        src_chars += len(norm(src))
        gold_chars += sum(len(t) for _, t in gold)
        gi = 0
        for r in annotate(src, chars):
            nt = norm(r["text"])
            if not nt:
                continue
            while gi < len(gold) and nt[:20] not in gold[gi][1] and gold[gi][1][:20] not in nt:
                gi += 1
            if gi >= len(gold):
                break
            gl = gold[gi][0]
            tot += 1
            reasons.setdefault(r["reason"], [0, 0])
            reasons[r["reason"]][0] += 1
            if r["label"] == gl:
                reasons[r["reason"]][1] += 1
            if r["kind"] == "dial":
                dial += 1
                dial_ok += r["label"] == gl
            if r["certain"]:
                cert += 1
                cert_ok += r["label"] == gl
            else:
                unc += 1
    return {"units": tot, "certain": cert, "certain_ok": cert_ok,
            "certain_agreement": round(cert_ok / cert, 4) if cert else 0,
            "uncertain": unc, "uncertain_ratio": round(unc / tot, 4) if tot else 0,
            "dialogue_units": dial,
            "dialogue_rule_accuracy_all": round(dial_ok / dial, 4) if dial else 0,
            "src_chars": src_chars, "gold_chars": gold_chars, "reasons": reasons}

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("args", nargs="*")
    ap.add_argument("--out"); ap.add_argument("--uncertain"); ap.add_argument("--apply")
    ap.add_argument("--eval", action="store_true"); ap.add_argument("--range", default="92-111")
    a = ap.parse_args()
    if a.eval:
        src_dir, gold_dir, reg = a.args
        lo, hi = map(int, a.range.split("-"))
        print(json.dumps(evaluate(src_dir, gold_dir, load_registry(reg), lo, hi),
                         ensure_ascii=False, indent=1))
        return
    src, reg = a.args
    results = annotate(Path(src).read_text(encoding="utf-8"), load_registry(reg))
    apply_map = json.load(open(a.apply, encoding="utf-8")) if a.apply else None
    out = render(results, apply_map)
    if a.out:
        Path(a.out).write_text(out, encoding="utf-8")
    else:
        sys.stdout.write(out)
    if a.uncertain:
        Path(a.uncertain).write_text(json.dumps(uncertain_payload(results),
                                     ensure_ascii=False, indent=1), encoding="utf-8")
    unc = sum(1 for r in results if not r["certain"])
    print(f"units={len(results)} uncertain={unc}", file=sys.stderr)

if __name__ == "__main__":
    main()
