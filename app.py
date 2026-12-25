import numpy as np, streamlit as st, plotly.graph_objects as go
from plotly.subplots import make_subplots
from config import *
from hydraulics import system_head
from sim import simulate

st.set_page_config(page_title="Tower 1 water twin", layout="wide")
st.title("Tower 1 water twin")
st.caption("Domestic potable loop only (63 kL/day). Flushing and fire water are segregated. Design assumptions, not site data.")
sb = st.sidebar
pilot = sb.toggle("Pilot mode (70 kL TK-101)", True)
mode = sb.selectbox("PLC mode", ["AUTO", "LOCAL", "OFF"])
names = {"leak": "Pipe leak", "p101a_fail": "P-101A fails to start", "xv_stuck": "XV-201 stuck closed",
         "muni_out": "Municipal outage", "lt201_freeze": "LT-201 frozen at 60 %", "prv303_fail": "PRV-303 stuck open",
         "comms": "SCADA comms loss (2 h)", "cyber": "Unauthorised setpoint write", "power": "Power outage (1 h)"}
faults = {k: sb.slider(f"{names[k]}: start hour", 0.0, 23.0, 1.0, 0.1) for k in names if sb.checkbox(names[k])}
floor = sb.slider("Leak floor", 1, 35, 5); rate = sb.slider("Leak L/s", 0.1, 2.0, 0.5)
i101 = sb.slider("Initial TK-101 %", 11, 90, 70)
reset = sb.number_input("Reset hardwired trips at hour (0 = never)", 0.0, 23.9, 0.0)

@st.cache_data
def run(f, pilot, mode, floor, rate, i101, reset):
    return simulate(f, pilot=pilot, mode=mode, leak_floor=floor, leak_ls=rate, init101=i101, reset_h=reset or None)
R = run(faults, pilot, mode, floor, rate, i101, reset)
df, P = R["df"], R["P"]

hr = st.slider("Time of day (h)", 0.0, 23.99, 8.0, 0.05)
i = min(int(hr*3600/DT), len(df)-1); r = df.iloc[i]
colour = lambda p: "#2166ac" if p < 1.3 else "#1a9850" if p <= 4 else "#d73027"
t1, t2, t3, t4 = st.tabs(["3D tower", "Pressure and pump", "Trends and alerts", "KPIs and logs"])

with t1:
    fig = go.Figure()
    def line(pts, c, name, w=6):
        x, y, z = zip(*pts)
        fig.add_trace(go.Scatter3d(x=x, y=y, z=z, mode="lines", line=dict(color=c, width=w), name=name, hoverinfo="name"))
    def node(x, y, z, c, text):
        fig.add_trace(go.Scatter3d(x=[x], y=[y], z=[z], mode="markers+text", text=[text.split(":")[0]],
                                   hovertext=text, hoverinfo="text", marker=dict(size=6, color=c)))
    for f in range(35):
        fig.add_trace(go.Mesh3d(x=[0,10,10,0], y=[0,0,10,10], z=[Z[f]]*4, i=[0,0], j=[1,2], k=[2,3],
            color=colour(P[i,f]), opacity=0.55, hovertext=f"Floor {f+1}: {P[i,f]:.2f} bar", hoverinfo="text"))
    def tank(x, base, height, pct, name):
        for dx in (0, 5):
            for dy in (0, 5): line([(x+dx, dy, base), (x+dx, dy, base+height)], "gray", name, 3)
        top = base + height*pct/100
        fig.add_trace(go.Mesh3d(x=[x,x+5,x+5,x]*2, y=[0,0,5,5]*2, z=[base]*4+[top]*4, alphahull=0,
            color="#3399ff", opacity=0.7, hovertext=f"{name}: {pct:.1f} %", hoverinfo="text"))
    # tank heights drawn 3x for visibility
    tank(-20, -10, 12, r["TK101_true_%"], "TK-101")
    tank(2, 108, 7.5, r["TK201_true_%"], "TK-201")
    on = r.P101
    line([(-15,2,-3), (-2,2,-3), (-2,2,110), (2,2,110)], "#1f78b4" if r["Q201_true_m3h"] > 0 else "gray", "DN80 riser")
    for p, y in (("A", 0), ("B", 4)):
        state = "running" if on == p else "standby"
        tripped = R["events"].event.str.contains(f"P-101{p}.*locked").any()
        node(-9, y, -3, "green" if on == p else "red" if tripped else "orange", f"P-101{p}: {'locked out' if tripped else state}")
        node(-7, y, -3, "black", f"NRV-{p}")
    node(1, 2, 110, "green" if r["XV-201"] else "red", "XV-201: " + ("open" if r["XV-201"] else "closed"))
    node(8, 8, 107, "green" if r.P201_on else "red", f"P-201A/B: PT-301 {r['PT-301_bar']:.2f} bar")
    for (z, (elev, sp)), x, tag, pt in zip(PRV.items(), (13, 12, 11), ("PRV-303","PRV-302","PRV-301"), ("304","303","302")):
        line([(5,5,108), (x,5,108), (x,5,elev), (x,5,Z[ZONES[z][0]-1])], "#6a3d9a", f"Zone {z} downcomer", 4)
        node(x, 5, elev, "purple", f"{tag}: PT-{pt} {r[f'PT-{pt}_bar']:.2f} bar")
    fig.update_layout(height=750, showlegend=False, uirevision="keep", margin=dict(l=0,r=0,t=0,b=0),
                      scene=dict(aspectmode="manual", aspectratio=dict(x=1, y=0.6, z=2.2)))
    st.plotly_chart(fig, use_container_width=True)
    st.caption("Blue below 1.3 bar, green 1.3 to 4.0, red above 4.0. Tank heights exaggerated.")

with t2:
    a, b = st.columns(2)
    static = [(1.843 + (35-f)*3*BAR) if f >= 30 else
              next(sp + (e - Z[f-1])*BAR for z, (e, sp) in PRV.items() if f in ZONES[z]) for f in range(1, 36)]
    fig = go.Figure([go.Scatter(x=P[i], y=list(range(1,36)), mode="lines+markers", name="Dynamic", marker=dict(color=[colour(p) for p in P[i]])),
                     go.Scatter(x=static, y=list(range(1,36)), name="Static design", line=dict(dash="dot"))])
    for x in (1.3, 4.0): fig.add_vline(x=x, line_color="red")
    fig.update_layout(height=600, xaxis_title="bar(g)", yaxis_title="Floor")
    a.plotly_chart(fig, use_container_width=True)
    q = np.linspace(0, 60, 60); N = r.N or 0.9
    stat = T201["inlet"] - (T101["base"] + r["TK101_true_%"]/100*4)
    fig = go.Figure([go.Scatter(x=q, y=H0*N*N - K*q*q, name=f"Pump, N={N:.2f}"),
                     go.Scatter(x=q, y=[system_head(v, stat, 1) for v in q], name="System"),
                     go.Scatter(x=[36*N], y=[116.5*N*N], mode="markers", name="BEP", marker=dict(symbol="star", size=14))])
    if r["Q201_true_m3h"] > 0: fig.add_scatter(x=[r["Q201_true_m3h"]], y=[r.H_m], mode="markers", name="Operating point", marker=dict(size=13))
    fig.update_layout(height=600, xaxis_title="Q (m³/h)", yaxis_title="Head (m)", yaxis_range=[0, 160])
    b.plotly_chart(fig, use_container_width=True)

with t3:
    groups = [("Tank %", ["LT-101_%","LT-201_%"]), ("Flow L/s", ["FT-001_Ls","FT-201_Ls","demand_Ls","expected_Ls","residual_Ls"]),
              ("bar", ["PT-201_bar","PT-301_bar","PT-302_bar","PT-303_bar","PT-304_bar"]), ("kW", ["P101_kW"]), ("kWh/kL", ["kWh_per_kL"])]
    fig = make_subplots(rows=5, cols=1, shared_xaxes=True, subplot_titles=[g[0] for g in groups])
    for row, (_, cols) in enumerate(groups, 1):
        for c in cols: fig.add_scatter(x=df.hour[::6], y=df[c][::6], name=c, row=row, col=1)
    fig.add_vline(x=hr, line_dash="dot")
    fig.update_layout(height=1000)
    st.plotly_chart(fig, use_container_width=True)
    adv = R["events"][R["events"].tag == "AI-ADVISORY"]
    for k, e in adv.iterrows():
        st.warning(f"{e.time}  {e.event}")
        st.radio("Operator decision", ["Pending", "Confirm", "Reject"], key=f"adv{k}", horizontal=True)
    for z, v in R["leaks"].items(): st.write(f"Zone {z}: mean night residual {v:.2f} L/s")

with t4:
    st.dataframe(R["kpis"], hide_index=True, use_container_width=True)
    ev = R["events"].copy()
    ev["acknowledged"] = False
    ev = st.data_editor(ev, hide_index=True, use_container_width=True, disabled=["time","tag","event"])
    out = df.assign(interval_s=DT)
    for f in range(35): out[f"F{f+1:02d}_bar"] = P[:, f].round(3)
    st.download_button("Download sensor CSV", out.to_csv(index=False), "sensors.csv")
    st.download_button("Download alarm log CSV", ev.to_csv(index=False), "alarms.csv")
