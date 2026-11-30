"""Export the existing 20260908 report into the independent template input schema."""
import argparse,json
from pathlib import Path
import numpy as np
import pandas as pd

FEATURES=[('spread_bps','스프레드','bp'),('mid_return_5t_bps','직전 5틱 가격 변화','bp'),('mid_return_20t_bps','직전 20틱 가격 변화','bp'),('book_imbalance','최우선 호가 잔량 우위','비율'),('deep_depth_imbalance_6_10','깊은 호가 잔량 우위','비율'),('signed_aggr_flow_20','매수·매도 활동 우위','비율'),('vol_flow','거래 활동','수량'),('ofi_depth_10','10호가 주문 흐름','수량'),('bid_queue_depth_at_l1','최우선 매수 대기 잔량','수량'),('minute_of_session','진입 시각','개장 후 분')]
STAGES={'discovery':'discovery','validation':'val','original':'oos','july':'oos2'}
LABELS={'discovery':'발굴','validation':'Val','original':'OOS','july':'OOS2 · 7–8월'}

def number(v):
    return float(v) if v is not None and pd.notna(v) and np.isfinite(v) else None

def load(p):return json.loads(Path(p).read_text())

def export(source,output,keys=None):
    source=Path(source).resolve();output=Path(output).resolve()
    index=load(source/'visual/index.json')['algorithms']
    trace=pd.read_parquet(source/'conditions/traces.parquet')
    lookup={}
    for r in trace.to_dict('records'):
        k=(int(r['key']),r['period'],str(r['date']),str(r['symbol']).zfill(6),int(r['fill_tick']))
        assert k not in lookup
        lookup[k]=r
    out=dict(schema='strategy_distribution.v1',title='알고리즘 수익 구조 · 템플릿 적용 예시',
        selection_note='2026-09-08 기존 보고서의 선택된 14개 기록. 총평은 새 보고서의 관측 범위를 확인한 뒤 작성하는 빈 양식.',
        account_note='초기 1천만원 · 거래당 100만원 · 비용 23bp · BID1 평가 · 기존 1주 체결가격 재사용',
        source_note='저장된 단계별 계좌 원장과 조건식 복원 자료를 변환. 신호 재탐색·백테스트 재실행 없음. OOS2는 호가 잔량 감소 대체 입력이며 7/22·8/13은 부분 관측. 별도 4월 확대 구간은 이 4단계 예시에 합치지 않음. Teacher 원래 OOS는 원본 파일 2개 누락. 발굴·Val 및 추가 전략의 원래 OOS에는 기존 조건식 복원 자료가 없어 해당 조건값은 빈칸.',
        stage_order=['discovery','val','oos','oos2'],algorithms=[])
    for item in index:
        key=item['key']
        if keys and key not in keys:continue
        meta=load(source/f'conditions/{key:02d}.json');paths=load(source/f'visual/stages/{key:02d}.json')
        algo=dict(id=meta['id'],name=f'{key:02d} · '+item['name'],hypothesis=meta.get('title',''),expression=meta.get('signal'),
            conditions=[dict(label=d['label'],unit='틱' if d['kind'] in ['persistence','sequence'] else '조건식 단위',context=d.get('context','')) for d in meta['dims']],
            features=[dict(label=label,unit=unit) for _,label,unit in FEATURES],
            joint_kind='teacher_paths' if key==12 else 'rule_margins',assessment={},stages={})
        for old,new in STAGES.items():
            path=paths['stages'].get(old)
            if not path:continue
            days=[dict(date=d['date'],complete=d['start']<=32400,curve=d['curve'],minute_net=d['minute']) for d in path.get('days',[])]
            stage=dict(label=LABELS[old],input_kind='호가 대체 입력' if old=='july' else '실제 체결 입력',days=days,
                       notes='Teacher OOS 원본 파일 2개 누락' if key==12 and old=='original' else '')
            if not days:
                stage.update(trades=None,unavailable=path.get('unavailable','계좌 경로 없음'));algo['stages'][new]=stage;continue
            if old=='july':
                rank=item['original_rank'];sr=item['snapshot_rank']
                folder=source/f'july_august/algorithms/{rank:02d}' if rank else source.parent/f'snapshot_top10_distribution_20260907/algorithms/{sr:02d}'
                ac=pd.read_parquet(folder/'account_trades.parquet');ac=ac[ac.account_status.eq('FILLED')].copy()
                records=ac.to_dict('records')
            else:
                ac=pd.read_parquet(source/f'stage_accounts/{key:02d}_{old}/trades.parquet');ac=ac[ac.account_status.eq('FILLED')].copy()
                raw=pd.read_parquet(path['source'])
                if key==12:raw=raw[raw.date.astype(str).isin([d['date'] for d in days])].copy()
                else:raw=raw[raw.contract_id.eq(path['source_contract'])].copy()
                raw=raw.reset_index(drop=True);records=[]
                for account in ac.to_dict('records'):
                    r=raw.iloc[int(account['source_row'])].to_dict()
                    assert int(r['fill_tick'])==int(account['fill_tick']) and str(r['symbol']).zfill(6)==str(account['symbol']).zfill(6)
                    records.append({**r,**account})
            stage['trades']=[]
            for i,r in enumerate(records):
                date=str(r['date']);sym=str(r['symbol']).zfill(6)
                t=lookup.get((key,'july' if old=='july' else 'original' if old=='original' else old,date,sym,int(r['fill_tick'])))
                stage['trades'].append(dict(id=f'{date}:{sym}:{int(r["fill_tick"])}:{i}',date=date,symbol=sym,net=float(r['account_net_pnl_krw']),holding=number(r.get('holding_seconds')),
                    conditions=[number(x) for x in t['values']] if t else None,
                    margins=[number(x) for x in t['margins']] if t else None,
                    features=[number(r.get(name)) for name,_,_ in FEATURES],
                    signal_pass=bool(t['post_pass']) if t else None))
            algo['stages'][new]=stage
        out['algorithms'].append(algo)
        print('EXPORTED',key,flush=True)
    output.parent.mkdir(parents=True,exist_ok=True)
    output.write_text(json.dumps(out,ensure_ascii=False,allow_nan=False,separators=(',',':')),encoding='utf-8')
    print('INPUT',output,flush=True)

if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('--source',required=True,type=Path);p.add_argument('--output',required=True,type=Path);p.add_argument('--keys',nargs='*',type=int)
    args=p.parse_args();export(args.source,args.output,args.keys)
