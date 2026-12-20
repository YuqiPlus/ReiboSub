"""Conservative, track-level filtering. The reviewer receives one job at a time."""

from .discover import plan, ribbons, targets
from .evidence import split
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
        log.append({"name": name, "role": role, "confidence": score})
        return role if score >= 90 else "unknown"

    for i, g in enumerate(plan(evidence, trace)):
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
    for z in ribbons(evidence, trace):
        vs = [vote(f"ticker-{z['id']}-{j}", "ticker", z, j) for j in (0, 1)]
        if vs == ["ticker", "ticker"]:
            drops[z["id"]] = dict(z, category="ticker", group="ribbon")
    return drops, log


def denoise(frozen, evidence, reviewer):
    drops, log = decide(frozen, evidence, reviewer)
    if not set(drops).issubset({s["id"] for s in frozen["spans"] if s["role"] == "C"}):
        raise ValueError("Only caption tracks may be filtered")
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
        if len(split(row["t"])) != len(row["ids"]):
            raise ValueError("Ambiguous grouped caption")
        text = " ".join(t for i, t in zip(row["ids"], split(row["t"])) if i in keep)
        rows.append(dict(row, ids=keep, t=text))
    if any(b - a < 100 for a, b, t in flatten(rows)):
        raise ValueError("Filter would create a flash")
    return dict(
        frozen, rows=rows, spans=retained, filtered=list(drops.values()), reviews=log
    )
