"""Independent, deterministic tests for D-only market and phase observations."""
import unittest
from unittest.mock import patch

from scripts import cycle_research as cr


def day(names=('A',)):
    group = set(names)
    other = {str(i) for i in range(50)}
    hits = group | other
    return dict(by={'行业': group, '其他': other}, all=hits, u={c:(10,0) for c in hits},
                levels={c:1 for c in hits}, amt={c:10 for c in hits},
                daily={c:(10,10 if c in hits else .1) for c in hits | {'A','B'}})


class CycleResearchTest(unittest.TestCase):
    def test_funds_use_adjacent_verified_dates(self):
        data = dict(dates=['1','2','3'], by={'行业': dict(share=[1.,2.,2.5], net=[1,-2,3],turn=[10]*3)})
        self.assertEqual(cr.fund_signals(data,['1','2','3'],'行业'),(.5,(.3,2)))
        self.assertEqual(cr.fund_signals(data,['0','2','3'],'行业'),(.5,(.3,None)))
        self.assertEqual(cr.fund_signals(data,['1','2','4'],'行业'),(None,None))
        self.assertEqual(cr.fund_signals(data,['1','2b','3'],'行业'),(None,None))
        data['by']['行业']['net'][2]=float('nan')
        self.assertEqual(cr.fund_signals(data,['1','2','3'],'行业'),(.5,None))

    def test_market_and_breadth_use_different_denominators(self):
        tape = [day() for _ in range(20)] + [day('ABCDEF')]
        self.assertEqual(cr.basket(tape)['行业'],{'A'})
        self.assertEqual(cr.market_phase(tape)['phase'],'待确认')
        tape[-1]['daily'].update({str(k):(10.,1.) for k in range(3000)})
        self.assertEqual(cr.market_phase(tape)['phase'],'分歧')
        tape[-1]['all'].update({str(k) for k in range(100)})
        self.assertEqual(cr.market_phase(tape)['phase'],'过热')

    def test_peers_omit_current_stock_every_day_and_ignore_index_money(self):
        tape = [day() for _ in range(20)] + [day('ABCDEF')]
        crf = cr.sector_phase
        trial = crf(tape,'行业',set('ABCDEF'),(.4,(.2,3)))
        self.assertEqual((trial['phase'],trial['continued'],trial['added']),('高潮',1,5))
        peer = crf(tape,'行业',set('ABCDEF'),(.4,(.2,3)),'A')
        self.assertEqual((peer['continued'],peer['volume'],peer['flowDays']), (0,None,None))
        self.assertEqual(peer['features'][1],round(5/55*8,5))
        self.assertEqual(peer['features'][3],round(5/55*10/3,5))
        self.assertEqual(peer['top'],.2)

    def test_low_activity_conflict_and_short_history_are_distinct(self):
        tape = [day() for _ in range(21)]
        self.assertEqual(cr.sector_phase(tape,'行业',set())['phase'],'潜伏')
        self.assertEqual(cr.sector_phase(tape[:-1],'行业',set())['phase'],'待确认')
        self.assertEqual(cr.sector_phase(tape,'行业',set('ABCDE'))['breadth'],None)
        tape[-1]['daily'].update({k:(10.,1.) for k in 'BCDE'})
        self.assertEqual(cr.sector_phase(tape,'行业',set('ABCDE'),(.3,None))['phase'],'分歧')
        self.assertEqual(cr.pair_label('加速','加速'),'同步加速')
        self.assertEqual(cr.pair_label('加速','分歧'),'个股分歧')
        self.assertEqual(cr.pair_label('待确认','分歧'),'证据不足')

    @patch.object(cr,'_day')
    def test_no_lookahead_and_five_following_sessions(self, fetch):
        dates = [str(i) for i in range(100,132)]
        history = dict(sessions=dates,days=dict.fromkeys(dates,[]))
        fetch.side_effect=lambda root,d,rows: day('A' if d<='124' else 'B')
        first = cr.build_frames(None,history,{'124':['A']},{})
        self.assertEqual(fetch.call_args.args[1],'124')
        board = {d:(['A'] if d=='124' else ['B']) for d in dates[24:]}
        frames = cr.build_frames(None,history,board,{})
        self.assertEqual(first[0],frames[0])
        data = cr.public_study(frames)['days']
        self.assertEqual(len(data['124']['stocks']['A']['trail']),5)
        self.assertNotIn('features',data['124']['stocks']['A'])
        for d in dates[25:30]:
            self.assertIn('A',data[d]['offList'])
            self.assertNotIn('A',data[d]['stocks'])
        self.assertNotIn('A',data['130']['offList'])

    @patch.object(cr,'_day')
    def test_missing_session_resets_history(self, fetch):
        dates = [str(i) for i in range(100,125)]
        history = dict(sessions=dates,days=dict.fromkeys(dates,[]))
        fetch.side_effect=[day() for _ in range(20)]+[ValueError()]+[day() for _ in range(4)]
        frame, = cr.build_frames(None,history,{'124':['A']},{})
        self.assertEqual(frame['stock']['A']['phase'],'待确认')
        self.assertEqual(frame['sector']['行业']['features'],[])


if __name__=='__main__':
    unittest.main()
