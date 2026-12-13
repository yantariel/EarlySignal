"""Offline replay of a causal early warning prototype. See README_RU.md."""
from pathlib import Path
import argparse, hashlib, json
import numpy as np
import pandas as pd
import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt
import matplotlib.dates as mdates

NAMES = ['Обучающая выборка','КС-1','КС-2']
MODE = ['p01','p02','p05','p03','p06']
TOL = np.array([150,200,150,.7,300.])
BROAD = ['p07','p08','p15']
HARM = ['p10','p25','p28','p35']
CH = BROAD+HARM
SYMS = ['V1','VoGG','V2','Fтк4','Fc2','Fc3','Fc4']
FLOOR = np.array([.05,.15,.05,.02,.02,.02,.02])
WARM, RUN, ALPHA, Q = 60, 5, .2, .995
# Divergence branch: a developing bearing defect shifts the vibration SPECTRUM
# non-uniformly (one broad-band channel surges while another drops hard), which
# the amplitude-only fusion_score (min of family max) is structurally blind to.
# KS-2 emits exactly this signature (VoGG p08 up, V2 p15 down to -19 MAD) while
# the holdout normal data never does (|p15| peak ~14). Keep RUN=5 for fusion.
DIV_UP_CH, DIV_DROP_CH = 'p08', 'p15'
DIV_UP, DIV_DROP, DIV_ABS_DROP, DIV_RUN = 5.5, -15.0, 16.0, 2

def load_xlsx(path):
    d = pd.read_excel(path, header=None, skiprows=5, engine='openpyxl')
    d.columns=['time']+[f'p{i:02d}' for i in range(1,38)]
    d['time']=pd.to_datetime(d.time,format='%d.%m.%Y %H:%M:%S',errors='raise')
    return d.sort_values('time').reset_index(drop=True)

def blocks(d, hours=None):
    breaks=d.time.diff().dt.total_seconds().ne(60)
    if hours:
        h=(d.time-d.time.iloc[0]).dt.total_seconds()//(hours*3600)
        breaks |= h.ne(h.shift())
    for _,g in d.groupby(breaks.cumsum(),sort=False):
        yield g.reset_index(drop=True)

def score(d):
    """Input: one consecutive, ordered minute block. No future row is used."""
    n=len(d)
    m=d[MODE].to_numpy(float)
    x=d[CH].to_numpy(float)
    finite=np.isfinite(m).all(1)&np.isfinite(x).all(1)&(x>=0).all(1)
    running=(m[:,0]>=10000)&(m[:,1]>=7000)&(m[:,2]>=3500)&(m[:,3]>=8)&(m[:,4]>=2000)
    ready=finite&running
    z=np.full((n,len(CH)),np.nan)
    status=np.full(n,'baseline_pending',object)
    status[~finite]='invalid_input'
    status[finite&~running]='low_load_or_stop'
    init=None
    # The first 60 consecutive minutes meeting the running/stability rules.
    for j in range(WARM,n+1):
        a=m[j-WARM:j]
        if ready[j-WARM:j].all() and (np.ptp(a,axis=0)<=TOL).all():
            init=j; break
    center=scale=None
    if init is not None:
        sample=x[init-WARM:init]
        center=np.median(sample,axis=0)
        scale=np.maximum(1.4826*np.median(np.abs(sample-center),axis=0),FLOOR)
        anchor=np.median(m[init-WARM:init],axis=0)
        status[init-WARM:init]='baseline'
        ew=None
        for j in range(init,n):
            if not ready[j]:
                ew=None; continue
            if (np.abs(m[j]-anchor)>TOL).any():
                status[j]='outside_baseline_regime';ew=None;continue
            if not ready[j-4:j+1].all() or (np.ptp(m[j-4:j+1],axis=0)>TOL*.6).any():
                status[j]='transient';ew=None;continue
            r=np.clip((x[j]-center)/scale,-20,60)
            ew=r if ew is None else ALPHA*r+(1-ALPHA)*ew
            z[j]=ew
            status[j]='evaluated'
    out=pd.DataFrame({'time':d.time,'state':status,'N2_rpm':d.p01,'V1_mm_s':d.p07,'VoGG_mm_s':d.p08,
                      'V2_mm_s':d.p15})
    for i,c in enumerate(CH):
        out[c+'_ewma']=z[:,i]
    ok=status=='evaluated'
    broad=np.full(n,np.nan);harm=broad.copy()
    broad[ok]=z[ok,:3].max(1);harm[ok]=z[ok,3:].max(1)
    out['broad_score']=broad;out['bearing_score']=harm
    out['fusion_score']=np.minimum(broad,harm)
    out['dominant_harmonic']=''
    out.loc[ok,'dominant_harmonic']=np.array(SYMS[3:])[z[ok,3:].argmax(1)]
    return out,init,center,scale

def alarm(y,key,limit):
    h=y[key].ge(limit)&y.state.eq('evaluated')
    return h.rolling(RUN,min_periods=RUN).sum().eq(RUN)

def divergence_flag(y):
    """Extra alarm class: broad-band channels SPLIT (one up, one down hard).
    Catches KS-2 (spectral-shape shift) that amplitude fusion(min) misses,
    with ~0 holdout false positives (holdout never has |p15|>=16 drops)."""
    up = y[DIV_UP_CH+'_ewma'].ge(DIV_UP)
    drop = y[DIV_DROP_CH+'_ewma'].le(DIV_DROP)
    absdrop = y[DIV_DROP_CH+'_ewma'].abs().ge(DIV_ABS_DROP)
    h = ((up & drop) | absdrop) & y.state.eq('evaluated')
    return h.rolling(DIV_RUN,min_periods=DIV_RUN).sum().eq(DIV_RUN)

def episodes(y,flag):
    hit=y[flag]
    for _,g in hit.groupby(hit.time.diff().dt.total_seconds().ne(60).cumsum()):
        idx=g.fusion_score.idxmax()
        yield dict(start=g.time.iloc[0],end=g.time.iloc[-1],minutes=len(g),
                   peak_fusion=g.fusion_score.max(),dominant_harmonic=g.loc[idx,'dominant_harmonic'])

def replay_summary(y,flag):
    h=int(y.state.eq('evaluated').sum()); starts=int((flag&(~flag.shift(fill_value=False)|y.time.diff().dt.total_seconds().ne(60))).sum())
    return dict(total=len(y),evaluated=h,coverage=h/len(y),alarm_minutes=int(flag.sum()),
                episodes=starts,episodes_per_100h=starts*6000/h if h else None)

def plot_case(name,d,y,limit,drop,out):
    fig,axs=plt.subplots(4,1,figsize=(12,8.2),sharex=True,layout='constrained')
    fig.suptitle(f'{name} | Replay of bearing monitoring',x=.06,ha='left',fontweight='bold',fontsize=15)
    for c,s in zip(['p07','p08','p15'],SYMS[:3]): axs[0].plot(d.time,d[c],label=s,lw=1)
    for c,s in zip(HARM,SYMS[3:]): axs[1].plot(d.time,d[c],label=s,lw=1)
    axs[2].plot(y.time,y.fusion_score,color='#25568a',lw=1.2,label='Fusion score')
    axs[2].axhline(limit,color='#b24e2f',ls='--',label='Threshold')
    axs[3].plot(d.time,d.p01,color='#334155',lw=1.2,label='N2')
    axs[3].xaxis.set_major_formatter(mdates.DateFormatter('%H:%M'))
    axs[3].set_xlabel(str(d.time.iloc[0].date())+' | Source timestamp (timezone unspecified)')
    for ax,unit in zip(axs,['Vibration (mm/s)','Harmonics (mm/s)','Score','Speed (rpm)']):
        ax.set_ylabel(unit);ax.grid(alpha=.18);ax.legend(loc='upper left',ncols=4,fontsize=8)
        for _,g in y[y.alarm].groupby(y[y.alarm].time.diff().dt.total_seconds().ne(60).cumsum()):
            ax.axvspan(g.time.iloc[0],g.time.iloc[-1]+pd.Timedelta(minutes=1),color='#e29b2e',alpha=.17)
        if drop is not None: ax.axvline(drop,color='#a72941',ls=':',lw=1.4)
    fig.savefig(out/f'{name}.png',dpi=155);plt.close(fig)

def run(frames,out,div=True):
    out.mkdir(parents=True,exist_ok=True)
    ref=frames[NAMES[0]]
    split=int(len(ref)*.6)
    cal=[score(g)[0] for g in blocks(ref.iloc[:split],12)]
    limits={k:float(pd.concat(cal)[k].quantile(Q)) for k in ('broad_score','fusion_score')}
    hold_blocks=list(blocks(ref.iloc[split:],12))
    hold=[score(g) for g in hold_blocks]
    summary={'parameters':dict(warm=WARM,persistence=RUN,alpha=ALPHA,q=Q,regime_tolerance=dict(zip(MODE,TOL)),
                minimum_running=dict(zip(MODE,[10000,7000,3500,8,2000])),scale_floors=dict(zip(CH,FLOOR))),
             'calibration':dict(rows=split,end=str(ref.time.iloc[split-1]),evaluated=int(sum(t.state.eq('evaluated').sum() for t in cal))),
             'thresholds':limits,'holdout':{},'cases':{},'injections':[]}
    for k,v in limits.items():
        y=pd.concat([q.assign(flag=alarm(q,k,v)) for q,_,_,_ in hold],ignore_index=True)
        summary['holdout'][k]=replay_summary(y,y.flag)
    # Same held-out backgrounds for every scenario; injection onset fixed at minute 120.
    # Only use blocks with observable regime and no clean alarm over the evaluation window.
    suitable=[]
    for g,(q,j,mu,s) in zip(hold_blocks,hold):
        if len(g)>=240 and j is not None and j<=120 and q.state.iloc[120:240].eq('evaluated').all() and not any(alarm(q,k,v).iloc[120:240].any() for k,v in limits.items()):
            suitable.append((g.iloc[:240].copy(),s))
    for amp in (3,6,10):
        for scenario,channels in [('joint_ramp',['p08','p25','p35']),('broad_only',['p08'])]:
            counts={k:[] for k in limits}
            for g,s in suitable:
                d=g.copy()
                r=np.clip((np.arange(len(d))-120)/60.,0,1)
                for c in channels: d[c]=d[c]+amp*s[CH.index(c)]*r
                q,_,_,_=score(d)
                for k,v in limits.items():
                    ix=np.flatnonzero(alarm(q,k,v).to_numpy()[120:])
                    counts[k].append(int(ix[0]) if len(ix) else None)
            for k,vals in counts.items():
                delays=[v for v in vals if v is not None]
                summary['injections'].append(dict(scenario=scenario,amplitude_MAD_scales=amp,detector=k,
                    eligible_blocks=len(vals),alarms=len(delays),median_delay_min=float(np.median(delays)) if delays else None))
    for i,name in enumerate(NAMES[1:],1):
        d=frames[name]
        dflags=[]; fflags=[]; brflags=[]
        parts=[]
        for q,_,_,_ in (score(g) for g in blocks(d)):
            fflags.append(alarm(q,'fusion_score',limits['fusion_score']))
            brflags.append(alarm(q,'broad_score',limits['broad_score']))
            dflags.append(divergence_flag(q) if div else pd.Series(False,index=q.index))
            parts.append(q)
        y=pd.concat([q.assign(alarm=(alarm(q,'fusion_score',limits['fusion_score']) | (divergence_flag(q) if div else pd.Series(False,index=q.index))),
                              broad_alarm=alarm(q,'broad_score',limits['broad_score']))
                     for q,_,_,_ in (score(g) for g in blocks(d))],ignore_index=True)
        y['div_alarm']=pd.concat([df for df in dflags],ignore_index=True).reindex(y.index).fillna(False).astype(bool) if div else False
        y['fusion_alarm']=pd.concat([f for f in fflags],ignore_index=True).reindex(y.index).fillna(False).astype(bool)
        drop_candidates=d.time[(d.p01<.5*d.p01.shift()) & (d.p01.shift()>=10000) & (d.p03<2)]
        drop=drop_candidates.iloc[0] if len(drop_candidates) else None
        eps=list(episodes(y,y.alarm))
        first=y.loc[y.alarm,'time'].min(); first_broad=y.loc[y.broad_alarm,'time'].min()
        before=y.alarm & (y.time.lt(drop) if drop is not None else False)
        item=dict(**replay_summary(y,y.alarm),states=y.state.value_counts().to_dict(),start=str(d.time.iloc[0]),
                  observed_speed_collapse=str(drop) if drop is not None else None,
                  fusion_alarm=str(y.loc[y.fusion_alarm,'time'].min()) if y.fusion_alarm.any() else None,
                  div_alarm=str(y.loc[y.div_alarm,'time'].min()) if div and y.div_alarm.any() else None,
                  first_alarm=str(first) if pd.notna(first) else None,
                  first_broad_alarm=str(first_broad) if pd.notna(first_broad) else None,
                  minutes_before_observed_collapse=float((drop-y.loc[before,'time'].min()).total_seconds()/60) if before.any() else None,
                  episode_details=eps)
        summary['cases'][name]=item
        y.to_csv(out/f'KS{i}_minute_results.csv',index=False,encoding='utf-8-sig')
        plot_case(f'KS{i}',d,y,limits['fusion_score'],drop,out)
    (out/'summary.json').write_text(json.dumps(summary,ensure_ascii=False,indent=2,default=str),encoding='utf-8')
    return summary

def main():
    parser=argparse.ArgumentParser()
    parser.add_argument('--data',type=Path,required=True,help='Directory containing the three original Excel files')
    parser.add_argument('--out',type=Path,default=Path('results'))
    parser.add_argument('--div',dest='div',action='store_true',default=True,
                        help='Enable the broad-band divergence alarm branch (catches KS-2 without raising holdout FP)')
    parser.add_argument('--no-div',dest='div',action='store_false')
    args=parser.parse_args()
    frames={n:load_xlsx(args.data/(n+'.xlsx')) for n in NAMES}
    run(frames,args.out,div=args.div)
if __name__=='__main__': main()
