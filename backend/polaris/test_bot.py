"""Run against the upstream backend and the delivered model, without using the desktop."""
from pathlib import Path
from argparse import ArgumentParser
from copy import deepcopy
import os, sys, random

def check(base,strength,skip_rules):
    sys.path.insert(0,str(Path(base).resolve()))
    os.environ["GUANDAN_LOG_LEVEL"]="ERROR"
    from backend.game_engine import GuandanGame
    from backend.upgrade import LEVEL_RANKS,LEVEL_LABELS
    from backend.tribute import resolve_tribute
    import polaris,play
    roles=polaris.ROLES
    rng=random.Random(146771)
    def view(g):
        i=g.current_turn_index;r=roles[i]
        msg=[{k:v for k,v in e.items() if k in ['action','player','winner','finished','desc','cards']} for e in g.history]
        return dict(role=r,valid_moves=g.get_legal_moves_for_current_player(),last_move=g.last_move,
                    hand_cards=[c.id for c in g.hands[r]],history=msg,
                    remaining_counts={a:len(h) for a,h in g.hands.items()},level_rank=int(g.level_rank),
                    finished_players=g.finished_players,strength=strength)
    checks=early=late=0
    class Capture(GuandanGame):
        def _find_starter_idx(self):
            self.before={k:list(v) for k,v in self.hands.items()}
            return super()._find_starter_idx()
    for l,level in enumerate(LEVEL_RANKS):
        for j in range(6):
            order=list(roles);rng.shuffle(order)
            g=Capture("training-check")
            g.start_game(dict(rank_order=order),dict(levels={'A':l,'B':l},current_level=l,current_label=LEVEL_LABELS[l]))
            raw=g.before
            result=resolve_tribute(raw,dict(rank_order=order),g.level_rank)
            assert result==g.tribute_info
            assert all([c.id for c in raw[p]]==g.initial_hands[p] for p in roles)
            assert roles[g.current_turn_index]==result['first_player']
        g=GuandanGame("testing")
        g.start_game(previous_level_state={'current_level':l,'current_label':LEVEL_LABELS[l]})
        g.save_history=lambda:None
        assert g.level_rank==level
        visits=0
        tracking=play.Tracker()
        while g.state=='playing':
            v=view(g)
            moves=v['valid_moves']
            for m in moves:
                if not m['type']:continue
                found=polaris.kind(m['desc'],tuple(m['card_ids']),int(level))
                assert found==(m['type'],min(255,m['rank'])),(level,m,found)
                checks+=1
            info={}
            choice=polaris.choose_move(**v,explain=info)
            assert choice in {a['id'] for a in moves}
            if len(moves)>1:
                assert info["complete"]
                if visits==0 or visits%15==2:
                    # Redistribute only unseen cards. The public observation must not change.
                    copies=deepcopy(v)
                    other=[name for name in roles if name!=v['role']]
                    original={r:list(g.hands[r]) for r in other}
                    cards=sum(original.values(),[])
                    rng.shuffle(cards)
                    for r in other:
                        k=len(original[r]);g.hands[r],cards=cards[:k],cards[k:]
                    changed=view(g)
                    assert polaris.choose_move(**changed)==choice
                    for r in other:g.hands[r]=original[r]
                    assert copies==v
                if visits>3:
                    partial={**v,'history':[]}
                    partial_info={}
                    assert polaris.choose_move(**partial,explain=partial_info) in range(len(moves))
                    assert not partial_info['complete']
                visits+=1
            if v['role']=='User':
                state=dict(my_hand=v['hand_cards'],bot_cards_count={r:v['remaining_counts'][r] for r in roles[1:]},
                    recent_history=[dict(e,_hid=i) for i,e in enumerate(v['history'])][-64:],
                    last_player=(v['last_move'] or {}).get('player',''),level_rank=int(g.level_rank))
                w=tracking.arguments(state,moves)
                assert w['remaining_counts']==v['remaining_counts'] and w['finished_players']==v['finished_players']
                assert polaris.choose_move(**w,strength=strength)==choice
                late+=bool(v['finished_players']);early+=not v['finished_players']
            assert 'error' not in g.execute_move(v['role'],choice,moves)
        assert g.final_result is not None
    print("OK",len(LEVEL_RANKS),"levels,",checks,"descriptions,",early,late,"HTTP comparisons before and after first place")
    if not skip_rules:
        from check_rules import check as check_rules
        check_rules(str(base),polaris.LIB._name,500)

if __name__=='__main__':
    parser=ArgumentParser()
    parser.add_argument('base')
    parser.add_argument('--strength',default='strong')
    parser.add_argument('--skip-rules',action='store_true')
    check(**vars(parser.parse_args()))
