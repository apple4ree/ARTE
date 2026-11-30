"""Add the five profitable performance2 strategies to the meeting's saved-data analysis."""
import os
for k in ('OPENBLAS_NUM_THREADS','OMP_NUM_THREADS','MKL_NUM_THREADS'):
    os.environ[k]='1'
from pathlib import Path
from datetime import datetime, timezone
import ast,json,hashlib,time
import numpy as np
import pandas as pd
import pyarrow.parquet as pq
ROOT=Path('/home/dgu/tick/proj_claude_tick_finance')
SITE=ROOT/'docs/project_portal_mockups/hybrid_site'
DEST=SITE/'2026-09-10-meeting'
RUN=ROOT/'Sandbox_17/framework/Experiments/fixed_top250_d1_v1_o2_20260421_20260424_20260907T075112Z'
SOURCE=ROOT/'framework/Experiments/oos_top10_distribution_20260908'
load=lambda p:json.loads(Path(p).read_text())
def save(p,d):
    tmp=Path(str(p)+'.tmp')
    tmp.write_text(json.dumps(d,ensure_ascii=False,allow_nan=False,separators=(',',':')))
    tmp.replace(p)
def digest(p):return hashlib.sha256(Path(p).read_bytes()).hexdigest()
# Reuse the exact Top10 descriptive statistics functions, without running its dataset loop.
tree=ast.parse((SOURCE/'trade_statistics.py').read_text())
helpers=[n for n in tree.body if isinstance(n,ast.FunctionDef) and n.name in ('describe','bootstrap_mean','interval')]
B=2000
exec(compile(ast.Module(body=helpers,type_ignores=[]),str(SOURCE/'trade_statistics.py'),'exec'))

def compact_frame(f):
    f=f.reset_index(drop=True)
    g=f.groupby(['date','minute'],sort=False)
    ix=np.unique(np.r_[g.head(1).index,g.tail(1).index,g.y.idxmin(),g.y.idxmax()])
    return f.iloc[ix].copy()

def equity_days(path,account,coverage):
    pieces=[];scanned=0
    for batch in pq.ParquetFile(path).iter_batches(batch_size=500000,columns=['date','time','equity_krw']):
        f=batch.to_pandas()
        f['date']=f.date.astype(str)
        f['t']=f.time.to_numpy()%86400
        start=f.date.map(coverage).fillna(32400).to_numpy()
        f=f.loc[f.t>=start,['date','t','equity_krw']].rename(columns={'equity_krw':'y'})
        if len(f):
            f['minute']=np.floor(f.t/60).astype(int)
            pieces.append(compact_frame(f))
        scanned+=len(batch)
    compact=compact_frame(pd.concat(pieces,ignore_index=True))
    result=[];previous=float(account['initial_cash_krw'])
    for date in account['dates']:
        f=compact[compact.date.eq(date)]
        t=f.t.to_numpy();y=f.y.to_numpy();start=coverage.get(date,32400)
        assert len(f) and (np.diff(t)>=0).all(),(path,date)
        end=float(y[-1])
        if t[0]>start:
            t=np.r_[start,t];y=np.r_[previous,y]
        grid=np.arange(32400,55801,60)
        idx=np.searchsorted(t,grid,side='right')-1
        minute=[None if g<start or j<0 else round(float(y[j]-previous),3) for g,j in zip(grid,idx)]
        expected=float(account['daily_returns'][len(result)]['equity_krw'])
        assert abs(end-expected)<1e-5,(path,date,end,expected)
        net=y-previous
        result.append(dict(date=date,start=start,opening=previous,closing=end,net=end-previous,
                           min=float(net.min()),max=float(net.max()),
                           curve=[[round(float(tt-32400)/60,6),round(float(yy-previous),3)] for tt,yy in zip(t,y)],minute=minute))
        previous=end
    assert abs(sum(d['net'] for d in result)-account['net_pnl_krw'])<1e-5
    return result,scanned

def statistics(g,key,period):
    g=g.sort_values(['date','symbol','entry_tick']).reset_index(drop=True)
    dates,codes=np.unique(g.date,return_inverse=True);d=len(dates)
    period_index={'original':0,'april':1,'july':2,'discovery':3,'validation':4}[period]
    weights=np.random.default_rng(2700+key*10+period_index).multinomial(d,np.full(d,1/d),size=B)
    pnl=g.net_pnl_krw.to_numpy();win=pnl>0;loss=pnl<0;groups={}
    for label,mask in [('win',win),('loss',loss),('zero',pnl==0),('all',np.ones(len(g),bool))]:
        stats={}
        for name,column in [('net','net_pnl_krw'),('bps','net_bps'),('holding','holding_seconds')]:
            values=g[column].to_numpy(float);s=describe(values[mask])
            s['mean_ci']=interval(bootstrap_mean(values,mask,codes,weights));stats[name]=s
        stats['days']=int(g.loc[mask,'date'].nunique());stats['share']=float(mask.mean());groups[label]=stats
    a=groups['win']['net'];b=groups['loss']['net']
    top=lambda x:float(np.sort(np.abs(x))[-max(1,int(np.ceil(len(x)*.05))):].sum()/np.abs(x).sum()) if len(x) else None
    daily=[]
    for date,h in g.groupby('date',sort=True):
        v=h.net_pnl_krw.to_numpy()
        daily.append(dict(date=date,n=len(h),wins=int((v>0).sum()),losses=int((v<0).sum()),net=float(v.sum()),mean=float(v.mean()),
                          win_mean=float(v[v>0].mean()) if (v>0).any() else None,
                          loss_mean=float(v[v<0].mean()) if (v<0).any() else None))
    exits=[]
    for reason,h in g.groupby('exit_reason',dropna=False):
        v=h.net_pnl_krw.to_numpy()
        exits.append(dict(reason=str(reason),wins=int((v>0).sum()),losses=int((v<0).sum()),zeros=int((v==0).sum()),net=float(v.sum())))
    hist={}
    for name,col in [('net','net_pnl_krw'),('holding','holding_seconds')]:
        x=g[col].to_numpy(float);lo,hi=np.quantile(x,[.01,.99]);hi=hi if hi>lo else lo+1;edges=np.linspace(lo,hi,41)
        hist[name]=dict(edges=edges.tolist(),**{label:(np.histogram(np.clip(x[mask],lo,hi),edges)[0]/mask.sum()*100).tolist() if mask.any() else [0]*40 for label,mask in [('win',win),('loss',loss)]})
    assert sum(groups[k]['net']['n'] for k in ['win','loss','zero'])==len(g)
    return dict(n=len(g),days=d,groups=groups,payoff=a['mean']/abs(b['mean']) if win.any() and loss.any() else None,
                profit_factor=a['total']/abs(b['total']) if loss.any() else None,
                top5_win_share=top(pnl[win]),top5_loss_share=top(pnl[loss]),daily=daily,exits=exits,hist=hist)

perf=load(SITE/'performance2-data.json')
selected=[a for a in perf['algorithms'] if all(a['stages'][s]['net_pnl_krw']>0 for s in ['validation','oos','quote_proxy'])]
selected.sort(key=lambda a:-a['stages']['oos']['net_pnl_krw'])
assert len(selected)==5
print('SELECTED',[(a['id'],a['stages']['oos']['net_pnl_krw']) for a in selected],flush=True)
frozen=load(RUN/'04_frozen_strategies.json')['payload']['units']
validation=load(RUN/'05_validation/validation_artifact.json')['payload']['units']
final=load(RUN/'06_final/final_artifact.json')['payload']['units']
quote=load(ROOT/'Sandbox_17/runs/quote_proxy_70_20260722_20260814/result.json')['units']
coverage={c['date']:sum(int(v)*m for v,m in zip(c['known_market_start'].split(':'),[3600,60,1])) for c in perf['quote_proxy']['coverage']}
cache=DEST/'sandbox17-analysis'
cache.mkdir(exist_ok=True)
records=[];stat_records=[];sources=[]
for key,a in enumerate(selected,15):
    sid=a['id'];cachefile=cache/f'{key}.json'
    if cachefile.exists():
        cached=load(cachefile);assert cached['algorithm']['id']=='S17__'+sid
        records.append(cached['algorithm']);stat_records.append(cached['statistics']);sources.extend(cached['sources'])
        print('CACHED',key,flush=True);continue
    summaries={'discovery':frozen[sid]['discovery_summary'],'validation':validation[sid],'original':final[sid],'july':quote[sid]}
    algorithm=dict(key=key,id='S17__'+sid,source_id=sid,name='S17 · '+sid,cohort='sandbox17',stages={},
                   title=a['title'],source_page='performance2.html',source_run=perf['run_id'])
    stats=dict(key=key,id=algorithm['id'],periods={});source=[]
    for stage,u in summaries.items():
        start=time.monotonic();account=u['metrics']['portfolio']
        expected=a['stages'][{'original':'oos','july':'quote_proxy'}.get(stage,stage)]
        assert abs(account['net_pnl_krw']-expected['net_pnl_krw'])<1e-5
        days,rows=equity_days(account['artifacts']['equity'],account,coverage if stage=='july' else {})
        p=Path(account['artifacts']['ledger'])
        g=pd.read_parquet(p);g=g[g.status.eq('FILLED')].copy();g['date']=g.date.astype(str);g['symbol']=g.symbol.astype(str)
        assert len(g)==expected['fills'],(sid,stage,len(g),expected['fills'])
        assert abs(g.net_pnl_krw.sum()-expected['net_pnl_krw'])<1e-5
        assert (g.holding_seconds>=0).all()
        stats['periods'][stage]=statistics(g,key,stage)
        assert abs(stats['periods'][stage]['groups']['all']['net']['total']-sum(d['net'] for d in days))<1e-5
        algorithm['stages'][stage]=dict(days=days,summary=expected,input='QUOTE_PROXY' if stage=='july' else 'ACTUAL')
        source.append(dict(key=key,stage=stage,ledger=str(p.relative_to(ROOT)),ledger_sha256=digest(p),
                           equity=str(Path(account['artifacts']['equity']).relative_to(ROOT)),equity_rows=rows,
                           net=expected['net_pnl_krw'],fills=expected['fills']))
        print('DONE',key,stage,'rows',rows,'days',len(days),'trades',len(g),'sec',round(time.monotonic()-start,1),flush=True)
    j=algorithm['stages']['july']['days'];algorithm.update(net=sum(d['net'] for d in j),days=len(j),
       positive_days=sum(d['net']>0 for d in j),drawdown=a['stages']['quote_proxy']['max_drawdown'],fills=a['stages']['quote_proxy']['fills'])
    save(cachefile,dict(algorithm=algorithm,statistics=stats,sources=source))
    records.append(algorithm);stat_records.append(stats);sources.extend(source)
payload=dict(as_of='2026-09-10',generated_at=datetime.now(timezone.utc).isoformat(),
 selection=dict(source='performance2-data.json',source_sha256=digest(SITE/'performance2-data.json'),rule='Val, OOS and full 18-day July/August NET all positive; order by OOS NET descending',ids=[a['id'] for a in selected]),
 method=dict(curves='Saved Sandbox17 marked-to-market equity; previous-close daily baseline; per-minute first/last/min/max preserved. No account replay or exit changes.',
 statistics='Same Top10 describe/bootstrap_mean/interval functions; 2000 date-cluster bootstrap draws, minimum 5 observed dates per outcome group.',
 scope='Meeting sections 03/04: daily NET heatmap, stage equity paths, daily mean win/loss, holding distribution, outcome statistics.',
 source_statistics_sha256=digest(SOURCE/'trade_statistics.py'),partial_dates=['20260722','20260813']),
 algorithms=records,statistics=stat_records,sources=sources)
save(DEST/'sandbox17-additions.json',payload)
print('READY',len(records),flush=True)


