"""Conservative, track-level filtering. The reviewer receives one job at a time."""

from .discover import flashes, plan, ribbons, targets
from .evidence import norm, split
from .layout import flatten


def decide(trace, evidence, reviewer):
    drops = {}
    log = []

    def vote(name, kind, item, index):
        answer = reviewer(name, kind, item, index)
        if not isinstance(answer, dict):
            answer = {}
        role = answer.get("role")
        score = answer.get("confidence")
        if (
            not isinstance(role, str)
            or type(score) not in (float, int)
            or not 0 <= score <= 100
        ):
            role, score = "unknown", 0
        entry = {"name": name, "role": role, "confidence": score,
                 "reason": str(answer.get("reason", ""))[:180]}
        if kind == "flash":
            entry.update(id=item["id"], when=item["when"], trigger=item["reason"])
        log.append(entry)
        return role if score >= 90 else "unknown"

    groups = plan(evidence, trace)
    bands = ribbons(evidence, trace)
    fragments = flashes(evidence, trace)
    if getattr(reviewer, "adaptive", False):
        # A panel needs up to three separate views plus two comparisons.
        # A flash has at most three views and one later logo comparison.
        reviewer.allocate("visual", sum(5 if g["kind"] == "panel" else 2 for g in groups)
                          + 2 * len(bands) + 4 * len(fragments))
    for i, g in enumerate(groups):
        vs = [vote(f"{i}-{j}", "single", e, j) for j, e in enumerate(targets(g))]
        if not vs:
            continue
        category = None
        if g["kind"] == "panel":
            if len(vs) == 3 and len(set(vs)) == 1 and vs[0] in ("menu", "promo"):
                category = vs[0]
            elif len(set(vs)) > 1:
                a, b = [vote(f"{i}-seq{n}", "sequence", g, n) for n in (0, 1)]
                if a == b and a in ("menu", "promo"):
                    category = a
        elif len(vs) == 2 and vs[0] == vs[1] in ("sign", "poster", "logo"):
            # A poster must have both scene context and two independent confirmations.
            e = g["members"][0]
            if e["exact"] and (
                vs[0] != "poster"
                or any("海报" in s or "墙面" in s or "宣传牌" in s for s in e["desc"])
            ):
                category = vs[0]
        if category:
            for z in g["members"]:
                drops[z["id"]] = dict(z, category=category, group=i)
    for z in bands:
        vs = [vote(f"ticker-{z['id']}-{j}", "ticker", z, j) for j in (0, 1)]
        if vs == ["ticker", "ticker"]:
            drops[z["id"]] = dict(z, category="ticker", group="ribbon")
    conflicts = []
    for z in fragments:
        if z["id"] in drops:
            continue
        label = f"flash-{z['id']}"
        role = vote(label, "flash", z, 0)
        if (role == "editorial" and z["anchor"] and len(norm(z["t"])) >= 2
                and norm(z["t"]) in z["anchor"]["text"]):
            conflicts.append(z)
        noise = {"logo", "sign", "poster"}
        if role not in noise and role != "unknown":
            continue
        # A second view must be grounded in another OCR detection, or use
        # a different magnification of the very same verified frame.
        if not (role == "logo" and z["anchor"]):
            when, box = max(z["observations"], key=lambda pair: abs(pair[0]-z["when"]))
            wide = vote(label + "-wide", "flash", dict(z, when=when, box=box), 1)
            if role == "unknown" and wide in noise:
                role, wide = wide, role
            if role in noise and wide == "unknown":
                wide = vote(label + "-detail", "flash", z, 2)
            if role not in noise or wide != role:
                continue
        drops[z["id"]] = dict(z, category=role, group="flash")
    # Only re-open a disagreement if two separate occurrences of this exact
    # fragment at this location were confirmed as logo. Never majority-delete.
    for z in conflicts:
        peers = [q for q in drops.values() if q.get("group") == "flash"
                 and q["category"] == "logo" and q["anchor"] == z["anchor"]
                 and q["t"] == z["t"] and abs(q["when"] - z["when"]) >= 1500]
        if len(peers) < 2:
            continue
        times = sorted(q["when"] for q in peers)
        if times[-1] - times[0] < 1500:
            continue
        check = dict(z, compare=[times[0], z["when"], times[-1]])
        if vote(f"flash-{z['id']}-compare", "flash", check, 0) == "fixed_only":
            drops[z["id"]] = dict(check, category="logo", group="confirmation")
    return drops, log


def local_overlays(trace, evidence, reviewer):
    """A show can change its corner graphic mid-video. Ask about each actual observation."""
    from .content_review import line_at
    from .evidence import nearby, sim

    plans = []
    for z in trace["spans"]:
        if z["role"] != "C" or not z.get("xy"):
            continue
        x, y = z["xy"]
        if y > 140 or 300 < x < 660:
            continue
        hits = [(t, line[0]) for t, boxes in nearby(evidence, z["a"]-8000, z["b"]+8000)
                if (line := line_at(boxes, z["xy"])) and
                (sim(line[1], z["t"]) >= .68 or
                 len(norm(z["t"])) >= 2 and norm(z["t"]) in norm(line[1]))]
        live = [(t, box) for t, box in hits if z["a"] <= t < z["b"]]
        if len(hits) < 8 or not live or hits[-1][0]-hits[0][0] < 6000:
            continue
        t, box = live[len(live)//2]
        others = sorted((pair for pair in hits if abs(pair[0]-t) > 1500),
                        key=lambda p: abs(p[0]-t), reverse=True)
        if not others:
            continue
        times = [others[0][0], t]
        third = next((ms for ms, _ in others if abs(ms-times[0]) > 1500), None)
        if third is not None:
            plans.append(dict(z, box=box, when=t, compare=times+[third]))
    if getattr(reviewer, "adaptive", False):
        reviewer.allocate("local_overlays", len(plans))
    drops, log = {}, []
    for item in plans:
        vote = reviewer(f'local-{item["id"]}', "flash", item, 0)
        if not isinstance(vote, dict):
            continue
        log.append(dict(id=item["id"], vote=vote, times=item["compare"]))
        if (vote.get("role") == "fixed_only" and type(vote.get("confidence")) is int
                and 95 <= vote["confidence"] <= 100):
            drops[item["id"]] = dict(item, category="logo", group="local")
    if not drops:
        return dict(trace, local_overlay_review=log)
    result = filter_rows(trace, drops, [], None)
    return dict(trace, local_overlay_review=log, rows=result["rows"], spans=result["spans"],
                filtered=trace.get("filtered", []) + result["filtered"])


def denoise(frozen, evidence, reviewer, *, speech=None):
    drops, log = decide(frozen, evidence, reviewer)
    return filter_rows(frozen, drops, log, speech)


def filter_rows(frozen, drops, log, speech):
    from .caption_review import mentioned

    for s in frozen["spans"]:
        decision = drops.get(s["id"])
        if decision and decision["category"] in ("sign", "poster") and mentioned(frozen, s, speech):
            drops.pop(s["id"])
            log.append(dict(name="story-protection", id=s["id"], role="story",
                            reason="Dialogue or a nearby title references the label"))
    if not set(drops).issubset({s["id"] for s in frozen["spans"] if s["role"] == "C"}):
        raise ValueError("Only caption tracks may be filtered")
    # pack() can fuse consecutive runs of one line, or join several such
    # lines. A vote for a fragment must never erase its surviving neighbours.
    for row in frozen["rows"]:
        ids = row["ids"]
        if len(split(row["t"])) != len(ids) and not all(i in drops for i in ids):
            for i in ids:
                drops.pop(i, None)
    for entry in log:
        if "trigger" in entry:
            entry["filtered"] = entry["id"] in drops
    retained = [z for z in frozen["spans"] if z["id"] not in drops]
    # Keep the original blocks. Never reschedule a surviving line or re-sort its peers.
    rows = []
    for row in frozen["rows"]:
        ids = [i for i in row["ids"] if i in drops]
        if not ids:
            rows.append(row)
            continue
        if len(ids) == len(row["ids"]):
            continue
        keep = [i for i in row["ids"] if i not in drops]
        text = " ".join(t for i, t in zip(row["ids"], split(row["t"])) if i in keep)
        rows.append(dict(row, ids=keep, t=text))
    if any(b - a < 100 for a, b, t in flatten(rows)):
        raise ValueError("Filter would create a flash")
    # Report unlocated/ambiguous short captions as well. A short slice of a
    # longer dialogue or overlay is not itself a flash.
    checks = {}
    for r in log:
        if "trigger" in r:
            checks.setdefault(r["id"], []).append(r["name"])
    audit = [dict(id=s["id"], a=s["a"], b=s["b"], t=s["t"],
                  checks=checks.get(s["id"], []), filtered=s["id"] in drops)
             for s in frozen["spans"] if s["role"] == "C" and
             (s["b"]-s["a"] <= 550 or s["id"] in checks)]
    return dict(
        frozen, rows=rows, spans=retained, filtered=list(drops.values()), reviews=log,
        caption_audit=audit
    )
