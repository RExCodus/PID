import sys
from sim import simulate

has = lambda R, s: R["events"].apply(lambda e: s in e.tag + " " + e.event, axis=1).any()
S = [
 ("normal", {}, {}, lambda R: R["overflow"] == 0 and not R["leaks"] and not has(R, "HARDWIRED") and not has(R, "locked")),
 ("night leak", {"leak": 0}, {}, lambda R: 0.3 < R["leaks"].get(1, 0) < 0.7),
 ("P-101A fail", {"p101a_fail": 0}, {}, lambda R: has(R, "failed to start") and has(R, "P-101B run and flow proven")),
 ("XV stuck", {"xv_stuck": 0.2}, {}, lambda R: (has(R, "PSHH-201") or has(R, "no-flow")) and R["df"].query("hour>0.3")["Q201_true_m3h"].max() == 0),
 ("supply outage", {"muni_out": 0}, {"init101": 22}, lambda R: has(R, "LSLL-101")),
 ("LT-201 freeze", {"lt201_freeze": 0.1}, {}, lambda R: has(R, "LSHH-201") and R["overflow"] == 0 and R["df"]["TK201_true_%"].max() < 95.5),
 ("PRV-303 fail", {"prv303_fail": 1}, {}, lambda R: R["P"][:, 0].max() > 10 and has(R, "PAH-304")),
 ("comms + cyber", {"comms": 1, "cyber": 1.5}, {}, lambda R: has(R, "REJECTED") and R["overflow"] == 0),
 ("power outage", {"power": 0.2}, {}, lambda R: R["df"].query("hour>=0.2 and hour<=1.2")["Q201_true_m3h"].max() == 0 and R["df"].query("hour>1.25")["Q201_true_m3h"].max() > 0),
]
fails = 0
print(f"{'scenario':16}{'result':8}{'compliance %':>13}{'kWh/kL':>9}")
for name, f, kw, check in S:
    R = simulate(f, **kw)
    ok = bool(check(R)); fails += not ok
    v = R["kpis"].value
    print(f"{name:16}{'PASS' if ok else 'FAIL':8}{v[3]:13.1f}{v[2]:9.3f}")
    if not ok: print(R["events"].head(20).to_string(index=False))
sys.exit(1 if fails else 0)
