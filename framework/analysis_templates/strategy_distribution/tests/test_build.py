import copy,sys,unittest
from pathlib import Path
import numpy as np
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from build import check,describe,analyze_stage,VERSION

def sample():
    days=[];rows=[]
    for i,(net,complete) in enumerate([(100,True),(-40,True),(900,False)]):
        date=f'2026040{i+1}'
        minute=[0.]*390+[float(net)]
        if not complete:minute[:120]=[None]*120
        days.append(dict(date=date,complete=complete,curve=[[0 if complete else 120,0],[390,net]],minute_net=minute))
        rows.append(dict(id=str(i),date=date,symbol='000000',net=net,holding=10,conditions=[float(i)],margins=[float(i)],features=[]))
    stage=dict(label='OOS',input_kind='unit-test synthetic',days=days,trades=rows)
    a=dict(id='test',conditions=[dict(label='condition')],features=[],stages={'oos':stage})
    data=dict(schema=VERSION,title='test',account_note='synthetic',stage_order=['oos'],algorithms=[a])
    return data,a,stage

class BuildTests(unittest.TestCase):
    def test_integer_statistics(self):
        self.assertEqual(describe(np.array([10,20]))['mean'],15)

    def test_one_date_filter_for_paths_trades_and_conditions(self):
        data,a,s=sample();check(data)
        edges={'conditions':[np.linspace(0,3,25)],'features':[]}
        full=analyze_stage(a,s,True,1,100,edges);all_=analyze_stage(a,s,False,1,100,edges)
        self.assertEqual(len(full['days']),2)
        self.assertEqual(full['statistics']['n'],2)
        self.assertEqual(full['statistics']['groups']['all']['total'],60)
        self.assertEqual(full['conditions'][0]['win']['n'],1)
        self.assertEqual(all_['statistics']['groups']['all']['total'],960)
        self.assertEqual(all_['conditions'][0]['win']['n'],2)
        self.assertIsNone(full['statistics']['groups']['all']['ci'])

    def test_duplicate_trade_rejected(self):
        data,a,s=sample();s['trades'][1]['id']='0'
        with self.assertRaises(AssertionError):check(data)

    def test_equity_mismatch_rejected(self):
        data,a,s=sample();s['trades'][0]['net']=101
        with self.assertRaises(AssertionError):check(data)

    def test_missing_trace_does_not_remove_account_trade(self):
        data,a,s=sample();s['trades'][0]['conditions']=None;s['trades'][0]['margins']=None
        check(data)
        x=analyze_stage(a,s,True,1,100,{'conditions':[np.linspace(0,3,25)],'features':[]})
        self.assertEqual(x['statistics']['n'],2)
        self.assertEqual(x['conditions'][0]['win']['n'],0)

    def test_missing_ledger_not_zero_profit(self):
        data,a,s=sample();s['trades']=None
        x=analyze_stage(a,s,True,1,100,{'conditions':[],'features':[]})
        self.assertIsNone(x['statistics'])

if __name__=='__main__':unittest.main()
