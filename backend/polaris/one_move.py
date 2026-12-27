"""Pipe one public turn as JSON on stdin. Results use the trainer's original move IDs."""
import sys,json,argparse
from polaris import choose_move

def main():
    pa=argparse.ArgumentParser()
    pa.add_argument('--strength',choices=('fast','strong','max'),default='max')
    pa.add_argument('--details',action='store_true')
    a=pa.parse_args()
    state=json.loads(sys.stdin.buffer.read().decode('utf-8-sig'))
    valid=state.get('valid_moves') or state.get('moves')
    diagnostic={} if a.details else None
    chosen=choose_move(state['role'],valid,state.get('last_move'),state.get('remaining_counts'),
                       state['hand_cards'],state.get('history'),state.get('finished_players'),
                       level_rank=state['level_rank'],strength=a.strength,explain=diagnostic)
    data={'move_id':chosen,'move':next(x for x in valid if int(x['id'])==chosen)}
    if a.details and diagnostic:
        data['used_complete_record']=diagnostic['complete']
        info=diagnostic['diagnostics']
        data['duel_nodes']=int(info[1])
        data['simulations']=int(info[3])
        data['protected_exit']=bool(info[14])
    print(json.dumps(data,ensure_ascii=False))
if __name__=='__main__':main()
