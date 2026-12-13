
import datetime, statistics, json
# 0377 alarm logic replay against the recorded 2026-12-11 event.
# Input: recorded A0 (ADS A0 raw, flat 0.322 V) with the Bench Inject A0 override
# applied exactly as the entity history shows it (0.9 V from 07:22:06.78 to 07:24:11.71).
R0=61.0679; RL=10.0; VCC=5.0; DIV=2.1
WINDOW=20; TRIP=0.55; RESET=0.75
t0=datetime.datetime(2026,12,11,7,19,0)
inj_on=datetime.datetime(2026,12,11,7,22,6,780000)
inj_off=datetime.datetime(2026,12,11,7,24,11,712000)
ack_at=datetime.datetime(2026,12,11,7,22,41)
disarm_at=datetime.datetime(2026,12,11,7,23,47,955000)
buf=[]; state=0; quiet_until=None; events=[]; prev=0
base=0.322
for i in range(0, 6*60):                      # 1 Hz samples, 07:19:00 -> 07:25:00
    t=t0+datetime.timedelta(seconds=i)
    v = 0.9 if inj_on<=t<inj_off else base
    buf.append(v); buf=buf[-WINDOW:]
    a0=sum(buf)/len(buf)
    vs=a0*DIV
    rs=RL*(VCC-vs)/vs if vs>0.01 else float('nan')
    ratio=rs/R0 if R0>0.1 else float('nan')
    acked = ack_at<=t
    if t>=disarm_at:
        if state!=0: events.append((t,"DISARMED by operator (state was %d); evaluation stops"%state))
        state=0
        # disarmed: no trip evaluation at all (firmware branch 4)
        if abs((t-disarm_at).total_seconds())<0.5: pass
        continue
    if state==0 and ratio<=TRIP:
        state=1; events.append((t,"ALARM trip ratio %.2f <= %.2f"%(ratio,TRIP)))
    elif state==2 and quiet_until and t>=quiet_until:
        if ratio>=RESET: state=0; events.append((t,"quiet ended, recovered: cleared"))
        else: state=1; events.append((t,"RE-SOUND ratio %.2f"%ratio))
    if acked and state==1 and abs((t-ack_at).total_seconds())<0.5:
        if ratio>=RESET: state=0; events.append((t,"ACK + recovered: cleared"))
        else: state=2; quiet_until=t+datetime.timedelta(seconds=60)
        events.append((t,"ACK at ratio %.2f"%(ratio)))
    prev=state
for t,m in events: print(t.strftime("%H:%M:%S"), m)
print("\nrecorded (HA) for comparison:")
for line in ["07:22:13 ALARM trip: ratio 0.54 <= 0.55",
             "07:22:41 ACK while gas present (0.27): quiet 60 s",
             "07:23:41 quiet ended, gas still present: RE-SOUND ratio 0.27",
             "07:23:47 switch alarm_enabled -> off"]:
    print("   ",line)
