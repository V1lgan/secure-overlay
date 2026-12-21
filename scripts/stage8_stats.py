import csv
from pathlib import Path
from statistics import median, mean


def to_float(v):
    if isinstance(v, bool):
        return float(int(v))
    if isinstance(v, (int, float)):
        return float(v)
    if isinstance(v, str):
        s = v.strip()
        if s.lower() in ("true", "false"):
            return 1.0 if s.lower() == "true" else 0.0
        try:
            return float(s)
        except ValueError:
            return None
    return None


def summarize(rows: list[dict]) -> dict:
    numeric = {}
    for key in rows[0].keys():
        vals = []
        for r in rows:
            v = to_float(r.get(key))
            if v is not None:
                vals.append(v)
        if vals:
            numeric[key] = {
                "count": len(vals),
                "min": min(vals),
                "max": max(vals),
                "median": median(vals),
                "mean": round(mean(vals), 4),
            }
    return numeric


def main():
    base = Path("data/stage8")
    out_rows = []
    for csv_path in sorted(base.glob("*.csv")):
        if csv_path.name == "summary_stats.csv":
            continue
        with csv_path.open(encoding="utf-8") as f:
            rows = list(csv.DictReader(f))
        if not rows:
            continue
        for key, stats in summarize(rows).items():
            out_rows.append({"file": csv_path.name, "metric": key, **stats})
    with (base / "summary_stats.csv").open("w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=["file", "metric", "count", "min", "max", "median", "mean"])
        w.writeheader()
        w.writerows(out_rows)
    print("summary_stats.csv written:", len(out_rows), "rows")


if __name__ == "__main__":
    main()
