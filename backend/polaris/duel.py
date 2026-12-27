"""Start a small local series against an existing Gemini directory. Never write to that directory."""
from pathlib import Path
from datetime import datetime
import argparse,os,sys,subprocess,json
ROOT=Path(__file__).resolve().parent
def main():
    cli=argparse.ArgumentParser()
    cli.add_argument('--base',required=True)
    cli.add_argument('--gem',default=os.getenv('GUANDAN_GEMINI') or Path.home()/'Desktop'/'掼蛋',type=Path)
    cli.add_argument('--pairs',default=13,type=int)
    cli.add_argument('--jobs',default=2,type=int)
    cli.add_argument('--out',type=Path)
    a=cli.parse_args()
    for f in ['guandan_master_bot.py','guandan_engine.dll']:
        if not (a.gem/f).is_file():raise SystemExit(f'找不到 {a.gem/f}。请使用 --gem 或设置 GUANDAN_GEMINI。')
    where=a.out or ROOT/'results'/datetime.now().strftime('duel-%Y%m%d-%H%M%S.jsonl')
    where.parent.mkdir(exist_ok=True,parents=True)
    print(f'两队都用 max 档。新发 {a.pairs} 副，交换座位后共 {2*a.pairs} 局。',flush=True)
    subprocess.run([sys.executable,'-B',str(ROOT/'arena.py'),'--base',a.base,'--gem',str(a.gem),
        '--strength','max','--against','max','--pairs',str(a.pairs),'--jobs',str(a.jobs),'--out',str(where)],check=True)
    s=json.loads(where.with_suffix('.stats.json').read_text())
    print(f"北辰 {s['wins']}/{s['games']} 胜，场均净分 {s['average_net'][0]:+.2f}。")
    print("逐局明细保存在",where)
    if a.pairs<100:print("小样本只适合试运行，波动较大。")
if __name__=='__main__':main()
