"""Offline endgame planning. No capture, key or mouse input."""
from itertools import combinations
from random import Random
from unittest import TestCase

from vine_rules import DECK,Rules,best,pattern,plan,_choices


class Strategy(TestCase):
    cards=tuple('AY AR QY TR TG 7B 6Y 4G'.split())

    def test_reported_first_round_finishes_with_double_pair(self):
        seal,move=plan(self.cards,Rules(discards=3),150,4,3,{'quill'})
        self.assertEqual((seal,move.name,move.picks,move.score),('','双发',(0,1,3,4),164))

    def test_two_separate_pairs_can_beat_a_single_double_pair(self):
        # One double pair is 164. Two separate pairs are 104 + 100.
        rules=Rules(discards=3)
        move=plan(self.cards,rules,200,2,3)[1]
        self.assertEqual((move.picks,move.score),((0,1),104))
        remaining=tuple(c for i,c in enumerate(self.cards) if i not in move.picks)
        self.assertEqual(best(remaining,rules).score,100)
        self.assertEqual(plan(self.cards,rules,200,1,0)[1].name,'双发')

    def test_last_play_cannot_submit_a_known_loss_while_a_draw_remains(self):
        cards='AY AB AG 7R 7Y 6Y 3B 2G'.split()
        self.assertEqual(best(cards,Rules()).score,642)
        # Three aces have an out to four of a kind for 992.
        turn=plan(cards,Rules(discards=1),900,1,1)[1]
        self.assertEqual((turn.name,turn.picks),('弃牌',(3,4,5,6,7)))
        self.assertEqual(plan(cards,Rules(),900,1,0)[1].name,'三二互证')

    def test_keep_four_toward_a_boosted_straight_or_flush(self):
        for hand,bonus,needed,drop in [
                ('AY KR QY JB 9G 7B 6Y 4G','run_mult',1300,(4,5,6,7)),
                ('AY KR QY JB 8Y 7B 6Y 4G','blood',1000,(1,3,5,7))]:
            turn=plan(hand.split(),Rules(informants=(bonus,),discards=1),needed,1,1)[1]
            self.assertEqual((turn.name,turn.picks),('弃牌',drop))

    def test_spare_bonus_is_not_assumed_after_second_to_last_discard(self):
        cards='AY AR QY JB 9G 7B 6Y 4G'.split()
        rules=Rules(informants=('spare',),discards=2)
        move=plan(cards,rules,2000,2,2)[1]
        self.assertEqual((move.name,move.score),('成对',884))
        self.assertEqual(rules.discards,2)

    def test_fast_scoring_preserves_every_legal_subset_and_duplicate_slot(self):
        rng=Random(319)
        cases=['AY 2Y 3Y 4Y 5Y 5Y 5B 5G'.split(),'TB TY TR 5G 5G 5R 6R 7Y'.split()]
        cases.extend(rng.choices(DECK,k=8) for _ in range(75))
        for cards in cases:
            rules=Rules(informants=('heir','wind'),marks={4:'quill'})
            expected={}
            for n in range(1,6):
                for idx in combinations(range(8),n):
                    hand=[cards[i] for i in idx]
                    name=pattern(hand)
                    if name:expected[idx]=(name,rules.score(name,hand,idx))
            moves=_choices(cards,rules)
            self.assertEqual(len(moves),len(expected))
            self.assertEqual({m.picks:(m.name,m.score) for m in moves},expected)

    def test_keep_known_rose_conversion_instead_of_spending_the_four(self):
        rules=Rules({'同族':(65,9)},('crown','chain','blood'),4)
        cards='AR KR TG 6B 4R 4B 4G 2G'.split()
        seal,turn=plan(cards,rules,1500,4,4,{'quill','rose'})
        self.assertEqual((seal,turn.name,turn.picks),('','弃牌',(3,5,6,7)))
        # Feed the observed replacement cards. The resulting flush beats 1500.
        drawn='AR KR TY TG 9R 8G 4R 3Y'.split()
        rules.discards=3
        seal,turn=plan(drawn,rules,1500,4,3,{'quill','rose'})
        self.assertEqual((seal,turn.score),('rose',1557))
        self.assertEqual([drawn[i][0] for i in turn.picks],['T','8'])


class QuickStrategy(TestCase):
    def decide(self,hand,need=500,plays=4,discards=4,strategy='smart',effects=(),seen=()):
        rules=Rules(informants=effects,discards=discards)
        return plan(hand.split(),rules,need,plays,discards,strategy=strategy,seen=seen)[1]

    def test_default_strategy_is_flush(self):
        from vine import VinePlan
        self.assertEqual(VinePlan().strategy,'flush')

    def test_blue_opening_then_full_house(self):
        # BV1yvmSzEEsk, 00:59 and 01:12. Indices refer to screen order.
        opening='AB KR KG QY 9B 6B 5G 3G'
        for strategy in ('smart','flush'):
            draw=self.decide(opening,150,strategy=strategy)
            self.assertEqual((draw.name,draw.picks),('弃牌',(1,2,3,6,7)))
            move=self.decide('AR AB TB 9B 8G 6Y 6B 6G',150,discards=3,strategy=strategy)
            self.assertEqual((move.name,move.picks,move.score),('三二互证',(0,1,5,6,7),600))
        self.assertEqual(self.decide(opening,150,strategy='classic').name,'成对')

    def test_feathers_then_cash_out_or_conserve(self):
        hand='JY TR 2R KB KG JG 6G 3G'
        self.assertEqual(self.decide(hand,strategy='flush').picks,(0,1,2,3))
        self.assertEqual(self.decide(hand,150,strategy='flush').name,'双发')
        self.assertEqual(self.decide(hand,discards=1,strategy='flush').name,'双发')
        self.assertEqual(self.decide(hand,plays=1,discards=1,strategy='flush').name,'弃牌')
        self.assertEqual(self.decide(hand,plays=1,discards=0,strategy='flush').name,'双发')
        self.assertEqual(self.decide('KG JG TG 6G 3G 8Y QR 7B',strategy='flush').name,'同族')

    def test_known_outs_and_suit_bonuses_break_ties(self):
        hand='AB KB 9B 7G 5G 2G QR 4Y'
        self.assertEqual(self.decide(hand,strategy='flush').picks,(3,4,5,6,7))
        for extra in (dict(effects=('wind',)),dict(seen={'TB','JB','3B'})):
            self.assertEqual(self.decide(hand,strategy='flush',**extra).picks,(0,1,2,6,7))

    def test_alliance_keeps_original_suit_bonuses_and_ranks(self):
        hand='AB KG QB JG TB 2R 5R 7Y'
        united=self.decide(hand,effects=('alliance','snow'))
        self.assertEqual((united.name,united.score),('族中秘闻',151*19))
        self.assertEqual(self.decide(hand).name,'连环')
        repeated='AB AG QB JG TB 2R 5R 7Y'
        self.assertEqual(self.decide(repeated,effects=('alliance',)).name,'同族')
        self.assertEqual(self.decide('AY KR QY JR TY 2B 5G 7G',effects=('alliance',)).name,'族中秘闻')

    def test_heir_bonus_counts_each_unmarked_card_once_on_even_retrigger(self):
        rules=Rules(informants=('heir','even','even_mult'))
        self.assertEqual(rules.score('连环','6G 5Y 4R 3G 2B'.split()),3306)
        self.assertEqual(rules.score('连环','QY JG TR 9B 8R'.split()),3600)
        self.assertEqual(rules.score('散证',['8G']),319)
        self.assertEqual(rules.score('散证',['6G']),275)

    def test_last_redraw_is_spent_when_keeping_it_cannot_reach_the_target(self):
        hand='2Y 5Y 9Y KY 3B 7R JG 4G'.split()
        move=plan(hand,Rules(discards=1),15000,4,1,strategy='flush',seen=hand)[1]
        self.assertEqual((move.name,move.picks,move.reason),
                         ('弃牌',(4,5,6,7),'留4张月牙，追同族'))
        # Repeating the current best hand can reach 80, so keep the redraw.
        move=plan(hand,Rules(discards=1),80,4,1,strategy='flush',seen=hand)[1]
        self.assertEqual((move.name,move.reason),('散证','保留弃牌次数，先拿分'))

    def test_paired_forecast_is_repeatable_and_never_selects_absent_cards(self):
        hand='AY AR QB QG 9G 7B 6Y 4G'
        move=self.decide(hand,1200,plays=2,effects=('pair_mult',))
        self.assertEqual(move,self.decide(hand,1200,plays=2,effects=('pair_mult',)))
        self.assertTrue(1<=len(move.picks)<=5)
        self.assertEqual(tuple(sorted(set(move.picks))),move.picks)
        self.assertTrue(set(move.picks)<=set(range(8)))
        self.assertEqual(self.decide(hand,900,plays=1,discards=1).name,'弃牌')

    def test_shop_targets_played_types_but_respects_price_and_capacity(self):
        from collections import Counter
        from unittest.mock import Mock,patch
        from vine import shop_order,shop_pick,VinePlan
        played=Counter({'三二互证':4,'连环':2})
        reader=Mock()
        reader.words.return_value=[('知情者5/5',0,0)]
        items=[('同盟',7,1,1),('同心拉格',3,2,2),('烟熏拉格',3,3,3),('挑剔',1,4,4)]
        with patch('vine.store_offers',return_value=items),patch('vine.shop_funds',return_value=7):
            def pick(key):return shop_pick(reader,None,set(),shop_order(key,played))
            self.assertEqual(pick('smart')[0],'烟熏拉格')
            self.assertEqual(pick('flush')[0],'同心拉格')
            reader.words.return_value=[('知情者4/5',0,0)]
            self.assertEqual(pick('smart')[0],'同盟')
            self.assertEqual(pick('classic')[0],'同心拉格')
            items[:]=[items[-1]]
            self.assertIsNone(pick('flush'))
        with self.assertRaises(ValueError):VinePlan(strategy='invalid')
