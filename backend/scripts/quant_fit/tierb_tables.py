"""Markdown tables for docs/research/quant/07-tier-b-report.md from data_probe/raw/fit/tier_b_details.json.

Run:  cd backend && uv run --no-sync python -m scripts.quant_fit.tierb_tables   (or python scripts/quant_fit/tierb_tables.py)
"""
from __future__ import annotations

import json
from pathlib import Path

DETAILS = Path(__file__).resolve().parents[3] / "data_probe" / "raw" / "fit" / "tier_b_details.json"
CATS = ("politics", "economy", "crypto", "tech", "geopolitics", "culture", "other")


def f(x, nd=4):
    return "-" if x is None else f"{x:+.{nd}f}" if isinstance(x, float) else str(x)


def ci(c, nd=4):
    return "-" if not c or c[0] is None else f"[{c[0]:+.{nd}f}, {c[1]:+.{nd}f}]"


def main() -> None:
    d = json.loads(DETAILS.read_text(encoding="utf-8"))
    print("## data\n", json.dumps(d["data"]), "\n")
    c = d["calibration"]
    print("## calibration rows", c["rows"], "cv", c["cv_lambda"])
    print("\n| cell | a | b | train rows | test rows | test events | gain vs raw (log loss) | 95% CI | hand-set gain | 95% CI |")
    print("|---|---|---|---|---|---|---|---|---|---|")
    for h in (1, 7, 30, 90):
        for cat in (*CATS, "*"):
            r = c["cells"].get(f"{cat}|{h}")
            if not r:
                continue
            ship = " **" if r.get("ci") and r["ci"][1] < 0 and cat != "*" else ""
            print(f"| {cat}{ship} \\| {h} d | {r['a']:+.3f} | {r['b']:.3f} | {r.get('n_train', '-')} | "
                  f"{r.get('n_test', '-')} | {r.get('test_events', '-')} | {f(r.get('gain'))} | {ci(r.get('ci'))} | "
                  f"{f(r.get('handset_gain'))} | {ci(r.get('handset_ci'))} |")
    print("\npooled", c["pooled"], "\nshipped cells", c["pooled_shipped_cells"], "\nselection", c["selection_check"])
    print("\n| horizon | set | log loss | Brier | REL | RES | UNC | ECE |\n|---|---|---|---|---|---|---|---|")
    for h, m in c["test_metrics"].items():
        for name in ("raw", "fitted", "shipped", "handset"):
            r = m[name]
            print(f"| {h} | {name} | {r['logloss']:.4f} | {r['brier']:.4f} | {r['rel']:.4f} | {r['res']:.4f} | "
                  f"{r['unc']:.4f} | {r['ece']:.4f} |")
    print("\nceiling (MCB = log loss raw - log loss PAV, in-sample on each set)")
    print("| cell | train n | train MCB | train ECE | test n | test MCB | test ECE | test base rate |\n|---|---|---|---|---|---|---|---|")
    for k, v in c["ceiling"].items():
        tr, te = v.get("train", {}), v.get("test", {})
        print(f"| {k} | {tr.get('n', '-')} | {tr.get('mcb', '-')} | {tr.get('ece_raw', '-')} | {te.get('n', '-')} | "
              f"{te.get('mcb', '-')} | {te.get('ece_raw', '-')} | {te.get('base_rate', '-')} |")
    print("\nreliability (all horizons, test)")
    for name in ("raw", "fitted"):
        print(name, json.dumps(c["test_metrics"]["all"][name].get("reliability")))
    print("\ngbm", json.dumps(c["gbm_challenger"]))

    i = d["info_arrival"]
    print("\n## info arrival pooled", json.dumps(i["pooled"]))
    print("\n| category | c | SE | train rows | test rows | gain vs c=1 (Gauss log score) | 95% CI | Beta-score gain | var ratio train c=1 | test c=1 | test fitted |")
    print("|---|---|---|---|---|---|---|---|---|---|---|")
    for cat, r in i["categories"].items():
        if "c" not in r:
            print(f"| {cat} | - | - | {r['n_train']} | {r['n_test']} | too few | | | | | |")
            continue
        b = r.get("beta_score_gain") or [None, None, None]
        print(f"| {cat} | {r['c']:.2f} | {r['se']:.2f} | {r['n_train']} | {r['n_test']} | {f(r['gain'])} | "
              f"{ci(r['ci'])} | {f(b[0])} {ci(b[1:])} | {r.get('var_ratio_train_c1', 0):.2f} | "
              f"{r['var_ratio_test_c1']:.2f} | {r['var_ratio_test_fit']:.2f} |")

    e = d["event_corr"]
    print("\n## event corr", json.dumps({k: v for k, v in e.items() if k not in ("categories", "block")}))
    print("\n| category | rho raw | SE | rho shrunk | train pairs |\n|---|---|---|---|---|")
    for cat, r in e["categories"].items():
        print(f"| {cat} | {f(r['rho_raw'], 3)} | {f(r['se'], 3)} | {r['rho_shrunk']:.3f} | {r['pairs']} |")
    print("\nblock", json.dumps(e["block"]))


if __name__ == "__main__":
    main()
