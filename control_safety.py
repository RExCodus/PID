from config import *

class HardwiredSafetyLayer:
    """Independent latched trips. Reads discrete switches on TRUE process values, never PLC data."""
    def __init__(self): self.trip = {}
    def evaluate(self, lvl101, lvl201, p201, p301, reset):
        cond = {"LSLL-101": lvl101 <= 10, "LSHH-201": lvl201 >= 95, "PSHH-201": p201 >= PSHH201,
                "LSLL-201": lvl201 <= 10, "PSHH-301": p301 >= PSHH301}
        new = [k for k, c in cond.items() if c and not self.trip.get(k)]
        for k, c in cond.items():
            if c: self.trip[k] = True
            elif reset: self.trip[k] = False
        return new
    def transfer_inhibit(self): return any(self.trip.get(k) for k in ("LSLL-101","LSHH-201","PSHH-201"))
    def booster_inhibit(self): return any(self.trip.get(k) for k in ("LSLL-201","PSHH-301"))

class PLC101Controller:
    def __init__(self, log, mode="AUTO"):
        self.log, self.mode = log, mode
        self.state, self.pump, self.N, self.timer, self.noflow = "IDLE", None, 0.0, 0.0, 0.0
        self.demand = False
        self.lock = {"A": False, "B": False}; self.run_s = {"A": 0.0, "B": 0.0}
        self.starts = self.good = 0

    def permissives(self, m):
        return {"source": m["lt101"] > 20 and not m["lsll101"], "demand": self.demand and not m["lshh201"],
                "valve path": m["xv_fb"], "pump healthy": not all(self.lock.values()),
                "VFD/comms": m["power"], "PT-201<12.5": m["pt201"] < 12.5}

    def stop(self, t, why):
        if self.state != "IDLE": self.log(t, "PLC-101", f"Stop P-101{self.pump}: {why}")
        self.state, self.pump, self.N, self.noflow = "IDLE", None, 0.0, 0.0

    def fail(self, t, tag, msg):
        self.log(t, tag, f"P-101{self.pump} {msg}; locked out")
        self.lock[self.pump] = True
        self.stop(t, "fault")

    def step(self, t, m):
        """Returns (pump, speed, xv_command)."""
        if m["lt201"] <= 40: self.demand = True
        if m["lt201"] >= 85: self.demand = False
        xv = self.demand or self.mode == "LOCAL"
        if self.mode == "OFF" or not m["power"] or m["inhibit"]:
            self.stop(t, "off / no power / hardwired inhibit")
            return None, 0.0, xv and not m["inhibit"]
        if self.state == "IDLE":
            ok = self.mode == "LOCAL" or all(self.permissives(m).values())
            healthy = [p for p in "AB" if not self.lock[p]]
            if ok and healthy:
                self.pump = min(healthy, key=self.run_s.get)          # runtime balancing
                self.state, self.N, self.timer = "STARTING", 0.80, 0.0
                self.starts += 1
                self.log(t, "PLC-101", f"Start command P-101{self.pump}")
        else:
            self.timer += DT
            self.run_s[self.pump] += DT if m["run_fb"] else 0
            if self.state == "STARTING":
                self.N = min(self.N + 0.1, 0.90)
                if self.timer >= 15:                                  # motor + flow/pressure proof
                    if m["run_fb"] and m["ft201"] >= 1.5:
                        self.state = "RUNNING"; self.good += 1
                        self.log(t, "PLC-101", f"P-101{self.pump} run and flow proven")
                    else: self.fail(t, "UA-101", "failed to start / no flow proof")
            else:
                self.N = min(max(self.N + 0.004*(5.0 - m["ft201"]), 0.55), 1.0)
                self.noflow = self.noflow + DT if m["ft201"] < 1.5 else 0
                if self.noflow >= 20: self.fail(t, "FAL-201", "no-flow trip")
                elif not self.demand and self.timer >= 300 and self.mode == "AUTO":
                    self.stop(t, "LT-201 reached 85 %")
        return self.pump, self.N, xv

class BoosterPIDController:
    """Velocity-form PI holding PT-301 at 1.50 bar."""
    def __init__(self, sp=1.5): self.sp, self.N, self.e1 = sp, 0.8, 0.0
    def step(self, pt, enabled):
        if not enabled:
            self.N, self.e1 = 0.8, 0.0
            return 0.0
        e = self.sp - pt
        self.N = min(max(self.N + 0.05*(e - self.e1) + 0.08*e, 0.4), 1.05)
        self.e1 = e
        return self.N
