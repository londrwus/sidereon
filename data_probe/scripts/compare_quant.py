import json, sys, time, uuid
import httpx

def run(port):
    s = str(uuid.uuid4())
    c = httpx.Client(base_url=f"http://localhost:{port}/api", headers={"X-Sidereon-Session": s}, timeout=120)
    c.post("/portfolio/demo").raise_for_status()
    time.sleep(25)  # background warmup: prices, matches, quant estimates
    sim = c.post("/risk/simulate", json={"horizon_days": 90}).json()
    plan = c.get("/plan", params={"horizon_days": 90}).json()
    model = c.get("/risk/model", params={"horizon_days": 90}).json()
    ev = c.get("/risk/events", params={"limit": 6}).json()
    return sim, plan, model, ev

out = {}
for port, tag in ((8012, "heuristic"), (8011, "fitted")):
    out[tag] = run(port)
for tag, (sim, plan, model, ev) in out.items():
    pc = sim.get("percentiles", {})
    print(f"== {tag}: start {sim.get('start_value_usd')}  p5 {pc.get('p5')}  p50 {pc.get('p50')}  var95 {sim.get('var95_usd', sim.get('var95'))}  "
          f"P(-10%) {sim.get('prob_loss_10pct')}  P(dd20) {sim.get('prob_drawdown_20')}  dd_p95 {sim.get('drawdown_p95')}  P(recover) {sim.get('prob_recover')}  CE {sim.get('certainty_equivalent')}")
    q = model.get("quant") or {}
    syms = [a["symbol"] for a in model.get("assets", [])]
    print("   vol:", {s: round(v, 3) for s, v in zip(syms, model.get("vol", []))})
    if q: print("   source:", dict(zip(syms, q.get("vol_source", []))))
    print("   tail shares:", [(e.get("market_id", "")[:8], round(x, 3)) for e, x in zip(sim.get("events", []), sim.get("event_cvar_share", []))][:6])
    for st in plan.get("steps", [])[:4]:
        print(f"   step: {st.get('kind')} {st.get('title', st.get('label'))!r} cost {st.get('cost_usd')} gain {st.get('gain_usd')} ce_gain {st.get('ce_gain_usd')} theta {st.get('theta')}")
    for e in ev[:4]:
        m = e["market"]
        ex = {x["symbol"]: round(x.get("delta", x.get("impact_yes_pct", 0)) or 0, 4) for x in e.get("exposures", [])[:5]}
        print(f"   event {m['question'][:50]!r} p={m.get('prob_yes', m.get('probability'))} exposures {ex}")
