"""Locked DESIGN ASSUMPTIONS. SI units; pressures in bar(g). Flushing (45 LPCD, 31.5 kL/d) and fire water are segregated and excluded."""
import math
DT, G, RHO, NU, EPS = 10.0, 9.81, 1000.0, 0.8e-6, 0.045e-3
BAR = RHO * G / 1e5                     # bar per m of water
FLOORS, FLATS_PER_FLOOR, DAILY_L = 35, 4, 140 * 5 * 90.0
Z = [(i - 1) * 3.0 + 1.5 for i in range(1, 36)]
ZONES = {1: range(1, 11), 2: range(11, 21), 3: range(21, 30), 4: range(30, 36)}
PRV = {1: (28.5, 1.30), 2: (58.5, 1.30), 3: (85.5, 1.50)}   # elevation m, setpoint bar
# tanks: level % is of gross depth
T101 = dict(gross_pilot=70e3, gross_campus=350e3, depth=4.0, base=-3.0)
T201 = dict(gross=36e3, depth=2.5, base=107.0, inlet=110.0)
# P-101: H = H0*N^2 - K*Q^2 (Q in m3/h); BEP 36 m3/h @116.5 m
H0, K, QBEP, ETA_BEP, ETA_MV = 145.0, (145 - 116.5) / 36**2, 36.0, 0.72, 0.92
BH0, BK = 24.0, 1.5                     # booster: Q in L/s, 2 L/s @ 18 m
PSHH201, PSHH301 = 13.5, 2.5
TAGS = ["FT-001","LT-101","LSLL-101","P-101A","P-101B","PT-201","FT-201","XV-201","LT-201","LSHH-201",
        "LSLL-201","P-201A","P-201B","PT-301","PT-302","PT-303","PT-304","FT-301","FT-302","FT-303","FT-304"]
# Convention: PT-301/FT-301 = booster zone 4; 302/303/304 = zones 3/2/1
