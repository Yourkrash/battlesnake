"""Show the live Duels 11x11 leaderboard and reference-snake positions.

    python3 local/ratings.py
    python3 local/ratings.py --top 40 --json
"""

from __future__ import annotations

import argparse
import json
import urllib.request

API = "https://arena.battlesnake.com/api"
REFS = {"novice", "apprentice", "journeyman", "expert"}


def get(url):
    req = urllib.request.Request(url, headers={"User-Agent": "battlesnake-monitor/1"})
    with urllib.request.urlopen(req, timeout=30) as resp:
        return json.loads(resp.read().decode("utf-8"))


def duels_id():
    for board in get(f"{API}/leaderboards"):
        if board.get("name") == "Duels 11x11":
            return board["id"]
    raise SystemExit("Duels 11x11 leaderboard not found")


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--top", type=int, default=30)
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args()

    lid = duels_id()
    data = get(f"{API}/leaderboards/{lid}/rankings")
    ranked = data.get("ranked") or []
    refs = [r for r in ranked if (r.get("snake_name") or "").lower() in REFS]
    cutoff = ranked[args.top - 1] if len(ranked) >= args.top else None

    if args.json:
        print(json.dumps({"leaderboard": data.get("leaderboard_name"),
                          "ranked": len(ranked), "top": ranked[:args.top],
                          "references": refs, "cutoff": cutoff}, indent=2))
        return

    print(f"{data.get('leaderboard_name')}: {len(ranked)} ranked snakes")
    print(f"top-{args.top} cutoff: "
          f"{cutoff['display_score']:.2f} (rank {cutoff['rank']}, {cutoff['snake_name']})"
          if cutoff else "top cutoff unavailable")
    print("\nreference snakes:")
    for r in sorted(refs, key=lambda x: x["rank"]):
        print(f"  #{r['rank']:3d} {r['display_score']:6.2f}  {r['snake_name']}")
    print(f"\ntop {args.top}:")
    for r in ranked[:args.top]:
        mark = " <- ref" if (r.get("snake_name") or "").lower() in REFS else ""
        print(f"  #{r['rank']:3d} {r['display_score']:6.2f}  {r['snake_name']}{mark}")


if __name__ == "__main__":
    main()
