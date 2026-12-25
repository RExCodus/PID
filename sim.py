"""Plant loop + advisory analytics/cyber guardrail. Fault dict: {name: start_hour}."""
import numpy as np, pandas as pd
from config import *
from hydraulics import *
from control_safety import *

def write_setpoint(role, comms_ok, value):
    """RBAC guardrail for remote booster setpoint writes."""
    return role == "engineer" and comms_ok and 1.3 <= value <= 2.2

def simulate(faults=None, hours=24, pilot=True, init101=70.0, init201=38.0, mode="AUTO",
             leak_floor=5, leak_ls=0.5, reset_h=None, seed=42):
    F, n = faults or {}, int(hours*3600/DT)
    q_all, base = demand(seed)
    rng = np.random.default_rng(seed + 1)
    events = []
    def log(t, tag, msg): events.append({"time": f"{int(t//3600):02d}:{int(t%3600//60):02d}:{int(t%60):02d}", "tag": tag, "event": msg})
    plc, safety, boost = PLC101Controller(log, mode), HardwiredSafetyLayer(), BoosterPIDController()
    cap101 = T101["gross_pilot" if pilot else "gross_campus"]
    V101, V201 = cap101*init101/100, T201["gross"]*init201/100
    ft201 = p201 = 0.0; p301 = 1.5; run_fb = False
    cus = {z: 0.0 for z in range(1, 5)}; alerted = set(); est = {}
    rows, P = [], np.zeros((n, 35))
    on = lambda name, t: name in F and t >= F[name]*3600
    flags, overflow, power_back = set(), 0, 0.0
    def edge(t, cond, tag, msg):
        if cond and tag not in flags: flags.add(tag); log(t, tag, msg)
        if not cond: flags.discard(tag)
    lt_noise = lambda v: round(v + rng.normal(0, 0.15), 1)

    for i in range(n):
        t, hr = i*DT, i*DT/3600
        l101, l201 = V101/cap101*100, V201/T201["gross"]*100
        outage = on("power", t) and t < F["power"]*3600 + 3600
        if outage: power_back = t + DT
        edge(t, outage, "POWER", "Mains power lost (1 h); all starters de-energised")
        comms = not (on("comms", t) and t < F["comms"]*3600 + 7200)
        edge(t, not comms, "COMMS", "SCADA link lost; PLC in local fallback")
        if on("cyber", t) and "CYBER" not in flags:
            flags.add("CYBER")
            if not write_setpoint("viewer", comms, 3.0):
                log(t, "SEC-001", "Unauthorised setpoint write (3.0 bar) REJECTED")

        lt201m = 60.0 if on("lt201_freeze", t) else lt_noise(l201)
        m = dict(lt101=lt_noise(l101), lt201=lt201m, ft201=max(ft201 + rng.normal(0, .02), 0),
                 pt201=p201 + rng.normal(0, .02), lsll101=safety.trip.get("LSLL-101", False),
                 lshh201=safety.trip.get("LSHH-201", False), inhibit=safety.transfer_inhibit(),
                 power=not outage and (power_back == 0 or t >= power_back + 30), run_fb=run_fb,
                 xv_fb=True)
        pump, N, xv_cmd = plc.step(t, m)
        booster_on = not outage and (power_back == 0 or t >= power_back + 60) and not safety.booster_inhibit()
        bN = boost.step(p301 + rng.normal(0, .01), booster_on)

        run_fb = pump is not None and not (pump == "A" and on("p101a_fail", t))
        xv = 0.0 if on("xv_stuck", t) else (1.0 if xv_cmd else 0.0)   # stem failure: feedback still "open"
        surf101, surf201 = T101["base"] + l101/100*4, T201["base"] + l201/100*2.5
        static = T201["inlet"] - surf101
        Q, H = solve_pump(N, static, xv) if run_fb else (0.0, 0.0)
        p201 = (H + surf101 - T101["base"])*BAR if run_fb else (static*BAR if V201 > 0 else 0)

        q = q_all[i].copy() if V201 > 0 else np.zeros(35)
        leak = np.zeros(35)
        if on("leak", t): leak[leak_floor-1] = leak_ls
        out = q + leak
        z4 = [f-1 for f in ZONES[4]]
        q4 = out[z4].sum()
        suction = surf201 - T201["base"]
        head = BH0*bN*bN - BK*q4*q4 if booster_on else 0
        p301 = (suction + max(head, 0) - friction(q4, 10, 0.05))*BAR

        for tag in safety.evaluate(l101, l201, p201, p301, reset_h is not None and abs(hr-reset_h) < DT/3600):
            log(t, tag, "HARDWIRED TRIP")
        if safety.transfer_inhibit(): Q, H, run_fb = 0.0, 0.0, False
        if safety.trip.get("LSHH-201"): xv = 0.0
        if safety.booster_inhibit(): p301, booster_on = suction*BAR, False
        ft201 = Q/3.6

        zp = {}
        for k, f in enumerate(ZONES[4]):
            P[i, f-1] = p301 + (T201["base"] - Z[f-1])*BAR - friction(out[f-1:35].sum(), 3, 0.04)*BAR
        ratio = 0
        for z in (1, 2, 3):
            idx = [f-1 for f in ZONES[z]]
            res, pout, pin, r = zone_pressures(z, out[idx], surf201, z == 1 and on("prv303_fail", t))
            P[i, idx] = res; zp[z] = pout
            if z == 1: ratio = r
        edge(t, P[i].max() > 4.5, "PAH-304", f"High floor pressure {P[i].max():.1f} bar")

        campus = 0 if pilot else 4*base[i]
        muni_on = (5 <= hr % 24 < 11 or 17 <= hr % 24 < 21) and not on("muni_out", t) and l101 < 95
        qin = (8.0 if pilot else 40.0)/3.6 if muni_on else 0.0
        V101 = min(max(V101 + (qin - ft201 - campus)*DT, 0), cap101)
        V201 = max(V201 + (ft201 - out.sum())*DT, 0)
        if V201 > T201["gross"]:
            if "OVF" not in flags: overflow += 1
            edge(t, True, "OVF", "TK-201 OVERFLOW"); V201 = T201["gross"]

        # advisory analytics: zone meter vs expected profile, night CUSUM
        ftz = {z: max(out[[f-1 for f in ZONES[z]]].sum() + rng.normal(0, .01), 0) for z in ZONES}
        night = 1 <= hr % 24 < 4
        for z in ZONES:
            r = ftz[z] - base[i]*len(ZONES[z])/35
            cus[z] = max(cus[z] + (r - 0.04)*DT, 0) if night else 0.0
            if cus[z] > 100:
                est.setdefault(z, []).append(r)
                if z not in alerted:
                    alerted.add(z); log(t, "AI-ADVISORY", f"Probable leak/anomaly in zone {z}, about {r:.2f} L/s. Operator confirmation required")

        kw = amps = margin = 0.0
        if Q > 0 or (run_fb and pump): kw, amps, margin = pump_electrics(Q, H, N, surf101 - T101["base"])
        rows.append({"hour": hr, "LT-101_%": m["lt101"], "LT-201_%": lt201m, "TK101_true_%": l101, "TK201_true_%": l201,
            "FT-001_Ls": qin, "FT-201_Ls": m["ft201"] if Q else 0.0, "Q201_true_m3h": Q, "H_m": H, "N": N if Q else 0,
            "demand_Ls": q.sum(), "expected_Ls": base[i], "residual_Ls": sum(ftz.values()) - q.sum(),
            "zone_flow_Ls": sum(ftz.values()), "PT-201_bar": p201, "PT-301_bar": p301, "PT-302_bar": zp[3],
            "PT-303_bar": zp[2], "PT-304_bar": zp[1], **{f"FT-30{5-z if z<4 else 1}_Ls": ftz[z] for z in ZONES},
            "P101_kW": kw, "P101_A": amps, "NPSH_margin_m": margin, "kWh_per_kL": kw/Q if Q > 0 else np.nan,
            "PRV303_stage_ratio": ratio, "P101": pump if run_fb else "-", "P201_on": booster_on, "XV-201": xv,
            "quality": "BAD:LT-201" if on("lt201_freeze", t) else "GOOD"})

    df = pd.DataFrame(rows)
    run = plc.run_s; tot = sum(run.values()) or 1
    m3 = (df["Q201_true_m3h"]*DT/3600).sum()
    kpis = [
        ("Water delivered per flat", df.demand_Ls.sum()*DT/140/(hours/24), "L/flat/day", "sum(Q_floor*dt)/140/days", "floor meters"),
        ("Unexplained water", 100*df.residual_Ls.sum()/max(df.zone_flow_Ls.sum(), 1e-9), "%", "(zone meters - floor meters)/zone meters", "FT-30x"),
        ("Pump energy intensity (floor 0.308)", (df.P101_kW*DT/3600).sum()/m3 if m3 else 0, "kWh/kL", "kWh / m3 lifted", "motor model, FT-201"),
        ("Pressure compliance", 100*((P >= 1.3) & (P <= 4.0)).mean(), "%", "in-band floor-steps / all", "35-floor model"),
        ("Pump successful starts", 100*plc.good/plc.starts if plc.starts else 0, "%", "proven / commanded", "PLC"),
        ("Tank overflow events", overflow, "count", "level > gross", "true level"),
        ("Runtime share P-101A", 100*run["A"]/tot, "%", f"A {run['A']/3600:.2f} h, B {run['B']/3600:.2f} h", "PLC timers")]
    return dict(df=df, P=P, kpis=pd.DataFrame(kpis, columns=["KPI","value","unit","formula","source"]),
                events=pd.DataFrame(events, columns=["time","tag","event"]), overflow=overflow,
                leaks={z: float(np.mean(v)) for z, v in est.items()})
