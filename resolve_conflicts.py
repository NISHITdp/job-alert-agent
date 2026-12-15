# File: resolve_conflicts.py: fixes a "two runs saved at the same time" clash in the save step.
#
# Rarely, two cloud runs overlap (cron-job.org and GitHub's own backup timer fire close together).
# Both change data/seen.json.gz, and the second one's `git pull --rebase` stops with a merge conflict,
# so its memory isn't saved and the run shows as failed. This script settles each clashing file:
#   seen.json.gz       -> keep every job either run has seen (so nothing gets emailed twice)
#   prep_state.json    -> keep every "already sent" mark from both runs
#   networking.json    -> keep the version from the run that sent most recently
#   anything else      -> keep this run's version (it's the newest)
# The save step then continues the rebase and pushes.
import gzip
import json
import subprocess
from pathlib import Path


def git(*args: str, binary: bool = False):
    out = subprocess.run(["git", *args], capture_output=True, check=True)
    return out.stdout if binary else out.stdout.decode()


def side(stage: int, path: str) -> bytes:
    """During a rebase, stage 2 = what's already on GitHub, stage 3 = this run's commit."""
    return git("show", f":{stage}:{path}", binary=True)


def main() -> None:
    files = [f for f in git("diff", "--name-only", "--diff-filter=U").splitlines() if f]
    if not files:
        raise SystemExit("No conflicted files: nothing to resolve.")
    for path in files:
        upstream, mine = side(2, path), side(3, path)
        if path.endswith("seen.json.gz"):
            a, b = json.loads(gzip.decompress(upstream)), json.loads(gzip.decompress(mine))
            merged = {**a, **b}
            for k in a.keys() & b.keys():                    # keep the earliest "first seen" time
                merged[k] = min(a[k], b[k])
            out = gzip.compress(json.dumps(merged).encode())
        elif path.endswith("prep_state.json"):
            a, b = json.loads(upstream), json.loads(mine)
            b["sent"] = {**a.get("sent", {}), **b.get("sent", {})}
            out = json.dumps(b, indent=1, sort_keys=True).encode()
        elif path.endswith("networking.json"):
            a, b = json.loads(upstream), json.loads(mine)
            out = upstream if a.get("last_sent", "") > b.get("last_sent", "") else mine
        else:
            out = mine
        Path(path).write_bytes(out)
        git("add", path)
        print(f"resolved {path}")


if __name__ == "__main__":
    main()
