"""Build a portable descriptive strategy report from normalized, frozen inputs."""
import os
for key in ('OMP_NUM_THREADS', 'OPENBLAS_NUM_THREADS', 'MKL_NUM_THREADS'):
    os.environ.setdefault(key, '1')
import argparse
import hashlib
import json
import shutil
from pathlib import Path
import numpy as np
from scipy.stats import mannwhitneyu, rankdata
from scipy.spatial.distance import cdist

HERE = Path(__file__).resolve().parent
VERSION = 'strategy_distribution.v1'

def save(path, value):
    Path(path).write_text(json.dumps(value, ensure_ascii=False, allow_nan=False,
                                    separators=(',', ':')), encoding='utf-8')

def finite(x):
    return x is not None and isinstance(x, (int, float, np.integer, np.floating)) and np.isfinite(x)

def describe(values):
    x = np.array([x for x in values if finite(x)], float)
    if not len(x):
        return dict(n=0, mean=None, sd=None, q=None, total=0)
    return dict(n=len(x), mean=float(x.mean()), sd=float(x.std(ddof=1)) if len(x)>1 else None,
                q=np.quantile(x, [0,.1,.25,.5,.75,.9,1]).tolist(), total=float(x.sum()))

def check(data):
    if data.get('schema') != VERSION:
        raise ValueError('schema must be '+VERSION)
    assert data.get('title') and data.get('account_note') and data.get('stage_order')
    ids = [a['id'] for a in data['algorithms']]
    assert len(ids) == len(set(ids)) and ids, 'unique algorithm ids required'
    for a in data['algorithms']:
        for stage, s in a['stages'].items():
            assert stage in data['stage_order']
            assert s.get('label') and s.get('input_kind')
            days = s.get('days') or []
            dates = [d['date'] for d in days]
            assert len(dates) == len(set(dates)) and dates == sorted(dates)
            for d in days:
                assert isinstance(d['complete'], bool)
                assert len(d['minute_net']) == 391
                assert len(d['curve']) and all(len(p)==2 and all(finite(x) for x in p) for p in d['curve'])
                assert all(0<=p[0]<=390 for p in d['curve'])
                assert all(l[0]<=r[0] for l,r in zip(d['curve'], d['curve'][1:]))
                assert all(v is None or finite(v) for v in d['minute_net'])
                assert finite(d['minute_net'][-1])
                assert abs(d['curve'][-1][1]-d['minute_net'][-1])<.02
                if d['complete']:
                    assert all(finite(v) for v in d['minute_net']), 'complete day cannot have missing minutes'
            rows = s.get('trades')
            if rows is None:
                continue
            trade_ids = [r['id'] for r in rows]
            assert len(trade_ids)==len(set(trade_ids)), 'duplicate trade id'
            for r in rows:
                assert r['date'] in dates and r.get('symbol') and finite(r['net'])
                assert r.get('holding') is None or (finite(r['holding']) and r['holding']>=0)
                for field, defs in [('conditions','conditions'), ('margins','conditions'), ('features','features')]:
                    v = r.get(field)
                    assert v is None or (len(v)==len(a.get(defs,[])) and all(x is None or finite(x) for x in v))
            for day in days:
                net = sum(r['net'] for r in rows if r['date']==day['date'])
                assert abs(net-day['minute_net'][-1])<.05, 'trade total differs from closing daily NET'

def boot_mean(values, mask, codes, weights):
    v=np.asarray(values,float); valid=mask & np.isfinite(v)
    n=np.bincount(codes[valid],minlength=weights.shape[1])
    if (n>0).sum()<5:
        return None
    total=np.bincount(codes[valid],weights=v[valid],minlength=weights.shape[1])
    denom=weights@n
    return np.divide(weights@total,denom,out=np.full(len(weights),np.nan),where=denom>0)

def interval(x):
    if x is None:
        return None
    v=x[np.isfinite(x)]
    return np.quantile(v,[.025,.975]).tolist() if len(v)>=len(x)*.95 else None

def histogram(values, edges):
    v=np.array([x for x in values if finite(x)],float)
    return (np.histogram(np.clip(v,edges[0],edges[-1]),edges)[0]/len(v)*100).tolist() if len(v) else []

def edges_for(values):
    x=[v for v in values if finite(v)]
    if not x:
        return np.linspace(0,1,25)
    low,high=np.quantile(x,[.01,.99])
    if low==high:
        low-=max(abs(low)*.05,.01);high+=max(abs(high)*.05,.01)
    return np.linspace(low,high,25)

def joint(rows, defs, seed, kind):
    if not defs:
        return dict(state='unavailable',reason='복원된 조건값 없음')
    if kind=='teacher_paths':
        field='joint_values'; basis='저장 모델의 실제 트리 말단 경로'
    else:
        field='margins'; basis='조건 통과 여유·구성값·지속 횟수·선행 간격의 순위'
    valid=[r for r in rows if r['net']>0 and r.get(field) and all(finite(x) for x in r[field])]
    dates=sorted({r['date'] for r in valid})
    dates=[d for d in dates if sum(r['date']==d for r in valid)>=10]
    if len(dates)<3:
        return dict(state='unavailable',reason='조건 조합이 복원된 수익 거래 10건 이상인 날짜가 3일 미만')
    rng=np.random.default_rng(seed)
    count=min(30,min(sum(r['date']==d for r in valid) for d in dates))
    selected=[]
    for d in dates:
        candidates=sorted([r for r in valid if r['date']==d],key=lambda r:r['id'])
        selected.extend(candidates[i] for i in rng.choice(len(candidates),count,replace=False))
    x=np.array([r[field] for r in selected]);labs=np.repeat(np.arange(len(dates)),count)
    if kind=='teacher_paths':
        dist=np.sqrt(cdist(x,x,metric='hamming'))
    else:
        ranks=np.column_stack([rankdata(c)/len(x) for c in x.T]);ranks=np.unique(ranks,axis=1)
        dist=cdist(ranks,ranks)/np.sqrt(ranks.shape[1])
    total=dist.sum()/(2*len(x))
    def effect(labels):
        within=sum(dist[np.ix_(labels==i,labels==i)].sum()/(2*count) for i in range(len(dates)))
        return float((total-within)/total) if total else 0.
    null=[effect(rng.permutation(labs)) for _ in range(199)]
    matrix=[[max(0,float(2*dist[np.ix_(labs==i,labs==j)].mean()-dist[np.ix_(labs==i,labs==i)].mean()-dist[np.ix_(labs==j,labs==j)].mean())) for j in range(len(dates))] for i in range(len(dates))]
    return dict(state='available',dates=dates,sample=count,matrix=matrix,effect=effect(labs),reference=np.quantile(null,[.1,.9]).tolist(),basis=basis)

def analyze_stage(a, s, complete_only, seed, reps, common_edges):
    days=[d for d in s.get('days',[]) if not complete_only or d['complete']]
    date_set={d['date'] for d in days}
    out={k:v for k,v in s.items() if k not in ('trades','days')}
    out['days']=days
    if s.get('trades') is None:
        out['statistics']=None
        return out
    rows=sorted([r for r in s['trades'] if r['date'] in date_set],key=lambda r:(r['date'],r['id']))
    dates=[d['date'] for d in days];codes=np.array([dates.index(r['date']) for r in rows],int)
    rng=np.random.default_rng(seed)
    weights=rng.multinomial(len(dates),np.full(len(dates),1/len(dates)),size=reps) if dates else np.empty((reps,0))
    net=np.array([r['net'] for r in rows]);masks={'win':net>0,'loss':net<0,'zero':net==0,'all':np.ones(len(rows),bool)}
    groups={}
    for name,mask in masks.items():
        stat=describe(net[mask]);stat['ci']=interval(boot_mean(net,mask,codes,weights))
        stat['holding']=describe([r.get('holding') for r,m in zip(rows,mask) if m])
        groups[name]=stat
    def top_share(v):
        return float(np.sort(np.abs(v))[-max(1,int(np.ceil(len(v)*.05))):].sum()/np.abs(v).sum()) if len(v) else None
    w=groups['win'];l=groups['loss'];edges=edges_for(net)
    out['statistics']=dict(n=len(rows),groups=groups,win_rate=float(masks['win'].mean()) if len(rows) else None,
        payoff=w['mean']/abs(l['mean']) if w['n'] and l['n'] else None,
        profit_factor=w['total']/abs(l['total']) if l['n'] else None,
        top5_win_share=top_share(net[masks['win']]),
        net_hist=dict(edges=edges.tolist(),win=histogram(net[masks['win']],edges),loss=histogram(net[masks['loss']],edges)),
        signal_evaluated=sum(r.get('signal_pass') is not None for r in rows),
        signal_pass=sum(r.get('signal_pass') is True for r in rows))
    out['daily_stats']=[]
    for date in dates:
        rs=[r for r in rows if r['date']==date]
        out['daily_stats'].append(dict(date=date,n=len(rs),win=describe([r['net'] for r in rs if r['net']>0]),loss=describe([r['net'] for r in rs if r['net']<0])))
    for field in ['conditions','features']:
        stats=[]
        for j,definition in enumerate(a.get(field,[])):
            x=np.array([r[field][j] if r.get(field) is not None and r[field][j] is not None else np.nan for r in rows])
            vw=x[masks['win'] & np.isfinite(x)];vl=x[masks['loss'] & np.isfinite(x)]
            bw=boot_mean(x,masks['win'],codes,weights);bl=boot_mean(x,masks['loss'],codes,weights)
            delta=float(2*mannwhitneyu(vw,vl,method='asymptotic').statistic/(len(vw)*len(vl))-1) if len(vw) and len(vl) else None
            e=common_edges[field][j]
            stats.append(dict(win=describe(vw),loss=describe(vl),delta=delta,difference_ci=interval(bw-bl) if bw is not None and bl is not None else None,
                edges=e.tolist(),hist_win=histogram(vw,e),hist_loss=histogram(vl,e),
                daily=[dict(date=d,win=describe(x[(codes==i)&masks['win']]),
                    rank=float(100*np.mean(vw<=np.median(x[(codes==i)&masks['win']&np.isfinite(x)]))) if np.any((codes==i)&masks['win']&np.isfinite(x)) else None) for i,d in enumerate(dates)]))
        out[field]=stats
    out['joint']=joint(rows,a.get('conditions',[]),seed,a.get('joint_kind','rule_margins'))
    return out

def build(source, output, reps=2000):
    source=Path(source).resolve();output=Path(output).resolve()
    assert output != HERE, 'write generated reports outside the template source directory'
    assert source not in {output/name for name in ['report.json','index.html','report.css','report.js','plotly.min.js']}, 'output would overwrite the input'
    assert reps>=100, 'bootstrap_replicates must be at least 100'
    data=json.loads(source.read_text(encoding='utf-8'));check(data)
    output.mkdir(parents=True,exist_ok=True)
    result={k:v for k,v in data.items() if k!='algorithms'}
    result.update(algorithms=[],provenance=dict(input_sha256=hashlib.sha256(source.read_bytes()).hexdigest(),builder_sha256=hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),bootstrap_replicates=reps))
    for i,a in enumerate(data['algorithms']):
        item={k:v for k,v in a.items() if k!='stages'};item['views']={}
        common={field:[edges_for([r[field][j] for s in a['stages'].values() for r in s.get('trades') or [] if r.get(field) is not None]) for j in range(len(a.get(field,[])))] for field in ['conditions','features']}
        for view,full in [('complete',True),('all',False)]:
            item['views'][view]={stage:analyze_stage(a,s,full,8120+i*17+j,reps,common) for j,(stage,s) in enumerate(a['stages'].items())}
        result['algorithms'].append(item)
        print('BUILT',a['id'],flush=True)
    save(output/'report.json',result)
    for name in ['index.html','report.css','report.js']:
        shutil.copy2(HERE/name,output/name)
    from plotly.offline import get_plotlyjs
    (output/'plotly.min.js').write_text(get_plotlyjs(),encoding='utf-8')
    print('REPORT',output/'index.html',flush=True)
    return result

if __name__=='__main__':
    parser=argparse.ArgumentParser()
    parser.add_argument('--input',required=True,type=Path)
    parser.add_argument('--output',required=True,type=Path)
    parser.add_argument('--bootstrap-replicates',type=int,default=2000)
    args=parser.parse_args();build(args.input,args.output,args.bootstrap_replicates)
