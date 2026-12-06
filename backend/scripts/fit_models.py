"""One-off fit of Sidereon's quant model pack -> backend/data/model_pack.json.

Run:  cd backend && uv run --no-sync python scripts/fit_models.py [--skip-events] [--skip-backtest]
Downloads are cached in data_probe/raw/fit/ (gitignored); re-runs never re-request a cached file.
Only coefficients are written; no raw venue data leaves the cache.
"""
from __future__ import annotations

import argparse
import json
import math
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
BACKEND = HERE.parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(BACKEND))

from quant_fit import backtest as BT  # noqa: E402
from quant_fit import data as D  # noqa: E402
from quant_fit import models as M  # noqa: E402

PACK = BACKEND / "data" / "model_pack.json"
DETAILS = D.CACHE / "fit_details.json"


def log(*a):
    print(time.strftime("%H:%M:%S"), *a, flush=True)


def fetch_all(events: bool) -> None:
    log("fetch: Alpha Vantage (cached symbols are skipped)")
    D.fetch_av()
    log("fetch: Binance archive, VIX, Treasury, H.10")
    D.fetch_binance()
    D.fetch_vix()
    D.fetch_treasury()
    D.fetch_h10()
    if events:
        sel = D.CACHE / "pm_selected.json"
        if not sel.exists():
            from app.services.matching import FactorGraph
            from quant_fit import events as E
            sel.write_text(json.dumps(E.select_markets(FactorGraph.load())), encoding="utf-8")
        D.fetch_pm_histories([m["tok"] for m in json.loads(sel.read_text(encoding="utf-8"))])


def fit_classes(panel: M.Panel, upto: int | None = None, x0: dict | None = None) -> dict:
    out = {}
    for c, members in M.CLASSES.items():
        out[c] = M.fit_gjr([panel.col(s)[:upto] for s in members])
    # thin early history: borrow from the nearest class
    for c, fb in (("crypto_alt", "crypto_major"), ("crypto_major", "crypto_alt"), ("fx", "bond")):
        if not out.get(c) and out.get(fb):
            out[c] = dict(out[fb], borrowed_from=fb)
            vols = [np.nanstd(panel.col(s)[:upto]) * math.sqrt(M.WEEKS) for s in M.CLASSES[c]
                    if np.isfinite(panel.col(s)[:upto]).sum() >= 8]
            if vols:
                out[c]["long_run_vol"] = round(float(np.median(vols)), 4)
            else:
                out.pop(c)
    return {c: v for c, v in out.items() if v}


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--skip-events", action="store_true")
    ap.add_argument("--skip-backtest", action="store_true")
    args = ap.parse_args()
    fetch_all(not args.skip_events)

    panel = M.Panel()
    log(f"panel: {len(panel.symbols)} symbols, weeks {panel.rdates[0]}..{panel.rdates[-1]}")
    details: dict = {"coverage": {s: [str(panel.rdates[panel.first_valid(s)]), int(np.isfinite(panel.col(s)).sum())]
                                  for s in panel.symbols}}

    log("GJR: class and factor fits (full sample)")
    class_garch = fit_classes(panel)
    factor_garch = {f: M.fit_gjr([panel.col(f)]) for f in M.FACTORS}

    log("factor covariance + EWMA half-life (out of sample)")
    cov, vols, corr = M.factor_cov_longrun(panel)
    hl = M.choose_halflife(panel)
    details["halflife"] = hl

    log("class beta priors + prior strength (out of sample)")
    beta_prior, resid = M.class_priors(panel)
    kres = M.choose_prior_weeks(panel)
    details["prior_weeks"] = kres

    log("point-in-time yearly refits (2010..2026)")
    pit = {}
    for Y in range(2010, 2027):
        upto = next(i for i, d in enumerate(panel.rdates) if d.year == Y)
        g = fit_classes(panel, upto)
        b, rv = M.class_priors(panel, upto=upto)
        pit[Y] = {"garch": g, "lrv": {c: v["long_run_vol"] for c, v in g.items()}, "beta": b, "resid": rv}
    params_by_year = {Y: v["garch"] for Y, v in pit.items()}
    lrv_by_year = {Y: v["lrv"] for Y, v in pit.items()}
    details["pit_garch"] = {Y: {c: {k: v[k] for k in ("alpha", "gamma", "beta", "long_run_vol")}
                                for c, v in g.items()} for Y, g in params_by_year.items()}

    log("long-run variance prior strength (QLIKE, 4-week)")
    n0 = M.choose_lrv_prior_weeks(panel, params_by_year, lrv_by_year)
    details["lrv_prior_weeks"] = n0

    log("VIX blend (QLIKE, next 4 weeks)")
    rows_etf = M.vol_forecasts(panel, M.CLASSES["etf_equity"], params_by_year, lrv_by_year, n0["best"])
    rows_single = M.vol_forecasts(panel, M.CLASSES["equity_single"], params_by_year, lrv_by_year, n0["best"])
    vix_etf = M.fit_vix_blend(rows_etf, 2014, panel.rdates)
    vix_single = M.fit_vix_blend(rows_single, 2014, panel.rdates)
    vix_all = M.fit_vix_blend(rows_etf + rows_single, 2014, panel.rdates)
    details["vix"] = {"etf_equity": vix_etf, "equity_single": vix_single, "pooled": vix_all}

    log("Student-t df by horizon")
    tdf = M.t_df_by_horizon(panel, class_garch, {c: v["long_run_vol"] for c, v in class_garch.items()})
    details["t_df"] = tdf

    events_out = {}
    if not args.skip_events:
        log("event impact")
        from app.services.matching import FactorGraph
        from quant_fit import events as E
        g = FactorGraph.load()
        markets = json.loads((D.CACHE / "pm_selected.json").read_text(encoding="utf-8"))
        fser, fmeta = E.factor_series(panel)
        raw = E.estimate(markets, fser)
        events_out, omega = E.shrink(raw, g)
        details["events"] = {"raw": raw, "omega": omega, "factor_series": fmeta,
                             "n_markets_selected": len(markets),
                             "n_with_history": sum(1 for m in markets if len(D.load_pm_history(m["tok"])) >= 2)}

    backtest = {}
    if not args.skip_backtest:
        log("backtest (weekly and 4-week, point in time)")
        fixed = {"k": kres["best"], "n0": n0["best"], "halflife": hl["best"],
                 "vix": (vix_all["oos"]["w_train"], vix_all["oos"]["b_train"]), "df": tdf["table"]}
        fitted = BT.Fitted(panel, pit, fixed)
        w1 = BT.run(panel, fitted, 1)
        w4 = BT.run(panel, fitted, 4)
        details["backtest_full"] = {"weekly": w1, "four_week": w4, "fixed": {k: v for k, v in fixed.items()}}
        backtest = {
            "weekly_var95": {"heuristic": w1["heuristic"], "fitted": w1["fitted"]},
            "four_week_var95": {"heuristic": w4["heuristic"], "fitted": w4["fitted"]},
            "subperiods_weekly": w1["subperiods"],
            "tick_loss_test": {"weekly": w1["tick_loss_dm"], "four_week": w4["tick_loss_dm"]},
            "mean_var95": {"weekly": w1["mean_var95"], "four_week": w4["mean_var95"]},
            "portfolios": [{"name": n, "weights": w} for n, w in BT.PORTFOLIOS.items()],
            "per_portfolio_weekly_breach": {n: {m: v[m]["breach_rate"] for m in v} for n, v in w1["per_portfolio"].items()},
            "period": w1["period"],
            "es_alpha": 0.025,
            "note": "pooled over portfolios (correlated): p-values overstate the effective sample; scalar "
                    "hyperparameters (k, n0, half-life, t df) chosen on the full sample, GARCH and class priors refit "
                    "yearly on data before each year, VIX blend weights fitted on data up to 2014",
        }

    now = datetime.now(timezone.utc)
    pack = {
        "version": now.date().isoformat(),
        "fitted_at": now.isoformat(timespec="seconds"),
        "params_frequency": "weekly",
        "sources": {
            "equities_etfs": {"source": "Alpha Vantage TIME_SERIES_WEEKLY_ADJUSTED (adjusted close)",
                              "licence": "free key, personal non-commercial", "symbols": D.AV_SYMBOLS,
                              "range": [details["coverage"]["SPY"][0], str(panel.rdates[-1])]},
            "crypto": {"source": "data.binance.vision spot daily klines (USDT pairs), Friday UTC close",
                       "licence": "CC BY-NC-SA 4.0 (these coefficients inherit it)", "symbols": D.CRYPTO,
                       "range": [details["coverage"]["BTC"][0], str(panel.rdates[-1])]},
            "vix": {"source": "Cboe VIX_History.csv", "licence": "Cboe public download"},
            "rates_usd": {"source": "US Treasury daily par yield curve; Fed H.10 broad dollar index",
                          "licence": "public domain"},
            "prediction_markets": {"source": "Polymarket gamma metadata + clob prices-history (daily), resolved "
                                             "markets created 2023-2025, volume >= $10k",
                                   "licence": "non-commercial ML use permitted by Polymarket (informal)"},
        },
        "factors": M.FACTORS,
        "factor_proxy": M.FACTOR_PROXY,
        "factor_vol_annual": dict(zip(M.FACTORS, np.round(vols, 4).tolist())),
        "factor_cov_annual": np.round(cov, 6).tolist(),
        "factor_corr": np.round(corr, 3).tolist(),
        "ewma_halflife_weeks": hl["best"],
        "factor_garch": {f: {k: v[k] for k in ("alpha", "gamma", "beta", "long_run_vol", "persistence",
                                                "half_life_weeks")} for f, v in factor_garch.items()},
        "class_garch": {c: {k: v[k] for k in ("alpha", "gamma", "beta", "long_run_vol", "persistence",
                                               "half_life_weeks", "n_series")} for c, v in class_garch.items()},
        "class_members": M.CLASSES,
        "class_beta_prior": beta_prior,
        "class_resid_vol": resid,
        "beta_prior_weeks": kres["best"],
        "long_run_var_prior_weeks": n0["best"],
        "vix_blend": {"weight": vix_all["weight"], "bias": vix_all["bias"], "applies_to": list(M.EQUITY_LIKE),
                      "formula": "log var_h = w*log(var_garch_h) + (1-w)*(log((VIX/100*s)^2*h/52) - 2*bias); "
                                 "s = asset trailing 52w RMS weekly return / SPY's",
                      "by_class": {"etf_equity": {k: vix_etf[k] for k in ("weight", "bias")},
                                   "equity_single": {k: vix_single[k] for k in ("weight", "bias")}}},
        "t_df_by_horizon_days": tdf["table"],
        "event_factor_shocks": {fid: {k: v[k] for k in ("shock", "se", "n_markets", "n_events", "raw", "raw_se", "prior")}
                                for fid, v in events_out.items()},
        "event_factor_shocks_units": "Delta = factor log return if YES minus if NO, YES = the factors.yaml 'up' reading; "
                                     "posterior after shrinkage toward the factors.yaml prior",
        "backtest": backtest,
    }
    PACK.write_text(json.dumps(pack, indent=1), encoding="utf-8")
    DETAILS.write_text(json.dumps(details, indent=1, default=str), encoding="utf-8")
    log(f"wrote {PACK} ({PACK.stat().st_size // 1024} KB) and {DETAILS}")


if __name__ == "__main__":
    main()
