"""Old and new answers of the same fixture, field by field: python3 compare.py <old>-bodies.json <new>-bodies.json
The times of the read (checked, generated, held for) are left out; sums made in another order may differ in the last
binary digit, so numbers are compared to a millionth."""
import json
import math
import sys

IGNORE = ("checked_at", "generated_at", "held_seconds", "serving", "new_since_last", "query_ms", "build_s", "refresh_error")


def clean(x):
    if isinstance(x, dict):
        return {k: clean(v) for k, v in x.items() if k not in IGNORE}
    if isinstance(x, list):
        return [clean(v) for v in x]
    return x


def diff(a, b, path="", out=None):
    out = [] if out is None else out
    if isinstance(a, dict) and isinstance(b, dict):
        for k in set(a) | set(b):
            if k not in a or k not in b:
                out.append((f"{path}/{k}", "only in " + ("old" if k in a else "new")))
            else:
                diff(a[k], b[k], f"{path}/{k}", out)
    elif isinstance(a, list) and isinstance(b, list):
        if len(a) != len(b):
            out.append((path, f"{len(a)} vs {len(b)} items"))
        for i, (x, y) in enumerate(zip(a, b)):
            diff(x, y, f"{path}[{i}]", out)
    elif isinstance(a, float) or isinstance(b, float):
        if not (isinstance(a, (int, float)) and isinstance(b, (int, float)) and math.isclose(a, b, rel_tol=1e-6, abs_tol=1e-6)):
            out.append((path, a, b))
    elif a != b:
        out.append((path, a, b))
    return out


if __name__ == "__main__":
    old, new = json.load(open(sys.argv[1])), json.load(open(sys.argv[2]))
    bad = 0
    for key in sorted(set(old) & set(new)):
        if old[key] is None or new[key] is None:
            print(f"{key}: no answer ({'old' if old[key] is None else 'new'})")
            bad += 1
            continue
        d = diff(clean(old[key]), clean(new[key]))
        bad += bool(d)
        print(f"{key}: {'same figures' if not d else f'{len(d)} differences'}", *d[:10], sep="\n  " if d else "")
    sys.exit(1 if bad else 0)
