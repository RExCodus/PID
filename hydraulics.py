import math
import numpy as np
from config import *

def demand(seed=42, steps=8640):
    """Returns per-floor demand (steps x 35, L/s) and the expected tower total (L/s)."""
    h = np.arange(steps) * DT / 3600
    base = 0.25 + 0.6 * ((h > 5) & (h < 23)) + 2.2*np.exp(-0.5*((h-8)/0.9)**2) + 1.8*np.exp(-0.5*((h-20.25)/1.1)**2)
    base *= DAILY_L / (base.sum() * DT)
    rng = np.random.default_rng(seed)
    noise = np.repeat(rng.gamma(8, 1/8, (steps // 30 + 1, 35)), 30, axis=0)[:steps]
    q = base[:, None] / 35 * noise
    return q * DAILY_L / (q.sum() * DT), base

def friction(q_ls, L, D):
    """Darcy-Weisbach head loss (m), Swamee-Jain factor."""
    if q_ls <= 1e-9: return 0.0
    v = q_ls / 1000 / (math.pi * D*D / 4)
    Re = v * D / NU
    f = 64/Re if Re < 2300 else 0.25 / math.log10(EPS/(3.7*D) + 5.74/Re**0.9)**2
    return f * L / D * v*v / (2*G)

def system_head(q, static, xv):
    """Transfer line head (m) at q m3/h: DN100 header, DN80 riser, fittings, XV (Kv 160)."""
    ls = q / 3.6
    v80 = ls / 1000 / (math.pi * 0.04**2)
    minor = 10 * v80**2 / (2*G)          # isolation valves, strainer, NRV, bends
    valve = (q / (160 * max(xv, 1e-3)))**2 / BAR
    return static + friction(ls, 8, 0.1) + friction(ls, 180, 0.08) + minor + valve

def solve_pump(N, static, xv):
    """Operating point: H0*N^2 - K*Q^2 = Hsys(Q). Returns (Q m3/h, H m)."""
    shut = H0 * N*N
    if xv <= 0 or shut <= static: return 0.0, shut
    lo, hi = 0.0, math.sqrt(shut / K)
    for _ in range(30):
        m = (lo + hi) / 2
        if shut - K*m*m > system_head(m, static, xv): lo = m
        else: hi = m
    return lo, shut - K*lo*lo

def pump_electrics(q, H, N, level101):
    r = q / (N * QBEP) if N > 0 else 0
    eta = max(ETA_BEP * (2*r - r*r), 0.08)
    # at shut-off draw roughly 35 % of BEP power, scaled by N^3
    p = max(RHO*G*(q/3600)*H / (eta*ETA_MV) / 1000, 6.0*N**3)
    amps = p * 1000 / (math.sqrt(3) * 415 * 0.85)
    npsha = 10.33 - 0.44 + level101 - 0.6*(q/36)**2
    npshr = 2.0*N*N + 2.0*(q/36)**2
    return p, amps, npsha - npshr

def zone_pressures(z, q_floor, surface, failed):
    """Downcomer zone 1-3. q_floor: L/s per floor (ordered low->high).
    Returns floor pressures (low->high), PRV outlet, PRV inlet, per-stage pressure ratio."""
    elev, sp = PRV[z]
    total = sum(q_floor)
    p_in = max((surface - elev - friction(total, surface-elev, 0.065)) * BAR, 0)
    out = p_in if failed else min(sp - 0.05*min(total/1.0, 2), p_in)
    ratio = math.sqrt(p_in / out) if z == 1 and not failed else p_in / max(out, 0.1)
    fl = list(ZONES[z]); res = [0.0]*len(fl); loss = 0.0; prev = elev
    for k in range(len(fl)-1, -1, -1):           # walk downward from PRV
        flow = sum(q_floor[:k+1])
        loss += friction(flow, abs(prev - Z[fl[k]-1]), 0.04)
        prev = Z[fl[k]-1]
        res[k] = out + (elev - prev - loss) * BAR
    return res, out, p_in, ratio
