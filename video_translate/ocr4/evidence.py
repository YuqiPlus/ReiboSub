"""Build the evidence ledger for one new run, not a cache lookup."""

import json
import sys
from pathlib import Path

from .lines import tracks
from .review import packets, review


def save(path, data):
    with path.open("x", encoding="utf8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)


def prepare(prefix, folder, llm):
    def read(part):
        return json.loads(Path(str(prefix) + "." + part + ".json").read_bytes())

    folder.mkdir()
    q, wh = read("q"), read("wh")
    duration = q["duration"]
    if duration != wh["duration"]:
        raise ValueError("两路音频长度不同")
    rows, logos = tracks(Path(str(prefix) + ".jsonl"), duration, 4)
    turns, stems = read("turns"), read("sep")
    tasks = list(packets(rows, q["words"], wh["words"], turns, stems, duration))
    save(folder / "screen.json", dict(removed=logos, lines=rows))
    save(folder / "packets.json", tasks)
    print(
        f"Screen: {len(rows)} lines, {len(logos)} fixed regions. Review: {len(tasks) if llm else 0} batches"
    )
    decisions = list(review(tasks, folder / "review")) if llm else [({}, []) for _ in tasks]
    count = sum(len(r) for r, _ in decisions)
    print(f"Reviewed {count}/{len(rows)} lines. Local fallback for remaining rows.")
    save(folder / "decisions.json", decisions)
    save(
        folder / "speech.json",
        dict(q=q["words"], wh=wh["words"], duration=duration, turns=turns, stems=stems),
    )


if __name__ == "__main__":
    prepare(Path(sys.argv[1]), Path(sys.argv[2]), "--review" in sys.argv)
