// 实战与教学面板（本地陪练版，2026-12-08）
// 四档分级：
//   beginner 初级  ：全部信息（各家剩牌/牌力评分/记牌推算/推荐+理由/教学日志）
//   mid      中级  ：少一些 —— 隐藏牌力评分、记牌推算；保留剩牌/推荐+理由/日志
//   upper    中高级：不全 —— 只给打法方向（不给具体牌、不高亮、无日志）；保留剩牌
//   expert   高级   :全盲 —— 打牌过程什么都不显示，靠自己记、自己推算
// 数据全部由 App 通过 props 传入，本组件只做展示与回调。
import React from 'react'
import { PLAYER_DISPLAY_NAMES } from '../lib/playerNames'

export const COACH_LEVELS = [
  { key: 'beginner', label: '初级', desc: '全部信息' },
  { key: 'mid', label: '中级', desc: '隐藏评分与记牌' },
  { key: 'upper', label: '中高级', desc: '只给方向' },
  { key: 'expert', label: '高级', desc: '全盲自算' },
]

const Section = ({ title, children }) => (
  <div className="bg-slate-900/70 border border-slate-700/70 rounded-xl px-3 py-2.5">
    <div className="text-[11px] tracking-widest text-emerald-400/90 font-bold mb-1.5">{title}</div>
    {children}
  </div>
)

export default function CoachPanel({
  level = 'beginner',
  onChangeLevel,
  botCounts = {},
  myCount = 0,
  strength = null,
  advice = null,
  adviceLoading = false,
  coachLog = [],
  cardCount = null,
  isMyTurn = false,
  gameStarted = false,
  onApplyAdvice,
  onRefreshAdvice,
  onOpenModels,
}) {
  const showCounts = level !== 'expert'
  const showStrength = level === 'beginner'
  const showCardCount = level === 'beginner'
  const showFullAdvice = level === 'beginner' || level === 'mid'
  const showDirection = level === 'upper'
  const showLog = level === 'beginner' || level === 'mid'

  const rows = [
    { key: 'User', label: '我（下家）', count: myCount, team: 'us' },
    { key: 'PartnerBot', label: PLAYER_DISPLAY_NAMES.PartnerBot || '对家', count: botCounts.PartnerBot ?? 27, team: 'us' },
    { key: 'RightBot', label: PLAYER_DISPLAY_NAMES.RightBot || '右家', count: botCounts.RightBot ?? 27, team: 'them' },
    { key: 'LeftBot', label: PLAYER_DISPLAY_NAMES.LeftBot || '左家', count: botCounts.LeftBot ?? 27, team: 'them' },
  ]
  return (
    <div className="h-full flex flex-col gap-2 overflow-y-auto pr-0.5 text-slate-200">
      <div className="text-center text-sm font-extrabold tracking-widest text-emerald-300 bg-emerald-900/40 border border-emerald-700/50 rounded-xl py-2">
        实战与教学
      </div>

      {/* 分级开关 */}
      <div className="bg-slate-900/70 border border-slate-700/70 rounded-xl px-2 py-2">
        <div className="grid grid-cols-4 gap-1">
          {COACH_LEVELS.map(l => (
            <button
              key={l.key}
              onClick={() => onChangeLevel && onChangeLevel(l.key)}
              className={`px-1 py-1.5 rounded-lg text-[11px] font-bold transition-colors border ${
                level === l.key
                  ? 'bg-emerald-600 border-emerald-400 text-white'
                  : 'bg-slate-800 border-slate-700 text-slate-400 hover:bg-slate-700'
              }`}
            >
              {l.label}
            </button>
          ))}
        </div>
        <div className="text-[10px] text-slate-500 mt-1 text-center">
          {COACH_LEVELS.find(l => l.key === level)?.desc}
        </div>
      </div>

      {/* 高级：全盲说明 */}
      {level === 'expert' && (
        <div className="bg-slate-900/70 border border-slate-700/70 rounded-xl px-3 py-4 text-center">
          <div className="text-2xl mb-1">🧠</div>
          <div className="text-sm font-bold text-slate-200">高级模式：全盲实战</div>
          <div className="text-xs text-slate-400 mt-1.5 leading-relaxed">
            剩牌、评分、记牌、推荐全部关闭。<br />
            自己记牌、自己推算、自己决策。<br />
            打完一局可看赛后复盘。
          </div>
        </div>
      )}

      {/* 各家剩牌 */}
      {showCounts && (
        <Section title="各家剩牌">
          <div className="grid grid-cols-2 gap-1.5">
            {rows.map(r => (
              <div key={r.key} className={`flex items-center justify-between rounded-lg px-2 py-1.5 border text-xs ${
                r.team === 'us' ? 'bg-sky-950/60 border-sky-800/60' : 'bg-rose-950/50 border-rose-900/60'
              }`}>
                <span className="font-semibold truncate">{r.label}</span>
                <span className={`font-extrabold text-sm ml-1 ${r.count <= 6 ? 'text-red-400 animate-pulse' : 'text-slate-100'}`}>
                  {gameStarted ? r.count : '—'}
                </span>
              </div>
            ))}
          </div>
          <div className="text-[10px] text-slate-500 mt-1">蓝=我方（我+对家） 红=对方</div>
        </Section>
      )}

      {/* 牌力评分（仅初级） */}
      {showStrength && (
        <Section title="我的牌力评分">
          {strength ? (
            <>
              <div className="flex items-end gap-2">
                <span className="text-2xl font-extrabold text-emerald-300 leading-none">{strength.score}</span>
                <span className="text-[10px] text-slate-400 mb-0.5">/ 100（启发式估算）</span>
              </div>
              <div className="h-1.5 bg-slate-800 rounded-full mt-1.5 overflow-hidden">
                <div className="h-full bg-gradient-to-r from-emerald-600 to-emerald-400" style={{ width: `${strength.score}%` }} />
              </div>
              <div className="mt-2 space-y-1">
                {[
                  { k: '控制牌', v: strength.parts?.['控制牌'] ?? 0, max: 24, hint: '2/王/A' },
                  { k: '炸弹', v: strength.parts?.['炸弹'] ?? 0, max: 24, hint: '含赖子补炸' },
                  { k: '结构', v: strength.parts?.['结构'] ?? 0, max: 22, hint: '对子整齐度' },
                  { k: '进度', v: strength.parts?.['进度'] ?? 0, max: 30, hint: '已出牌数' },
                ].map(({ k, v, max, hint }) => (
                  <div key={k} className="flex items-center gap-1.5 text-[10px]">
                    <span className="w-10 shrink-0 text-slate-300 font-semibold">{k}</span>
                    <div className="flex-1 h-1 bg-slate-800 rounded-full overflow-hidden">
                      <div className="h-full bg-emerald-500/70" style={{ width: `${Math.min(100, (v / max) * 100)}%` }} />
                    </div>
                    <span className="w-9 text-right text-slate-300 font-mono">{v}<span className="text-slate-600">/{max}</span></span>
                    <span className="w-16 shrink-0 text-slate-500 text-right">{hint}</span>
                  </div>
                ))}
              </div>
              {strength.summary && <div className="text-[10px] text-slate-500 mt-1.5 truncate" title={strength.summary}>手牌：{strength.summary}</div>}
            </>
          ) : (
            <div className="text-xs text-slate-500">开局后显示</div>
          )}
        </Section>
      )}

      {/* 记牌推算（仅初级） */}
      {showCardCount && (
        <Section title="记牌推算（外面三家合计）">
          {!gameStarted || !cardCount ? (
            <div className="text-xs text-slate-500">开局后显示：每点数还剩几张在外面。</div>
          ) : (
            <>
              <div className="grid grid-cols-4 gap-1">
                {(cardCount.rows || []).map(r => (
                  <div key={r.is_wild ? 'wild' : r.rank} title={`${r.label}：全场 ${r.total} 张，我手上 ${r.mine} 张，已出 ${r.played} 张，外面三家共 ${r.outside} 张`}
                    className={`rounded-md px-1 py-1 text-center border ${
                      r.outside === 0 ? 'bg-slate-800/40 border-slate-800 text-slate-600'
                        : r.is_wild ? 'bg-fuchsia-950/60 border-fuchsia-700/70'
                        : r.outside >= 4 && r.rank >= 13 ? 'bg-rose-950/60 border-rose-800/70'
                        : 'bg-slate-800/80 border-slate-700'
                    }`}>
                    <div className={`text-[11px] font-bold ${r.is_wild ? 'text-fuchsia-300' : r.rank >= 15 || r.rank === 14 ? 'text-amber-300' : 'text-slate-300'}`}>{r.label}</div>
                    <div className={`text-base font-extrabold ${r.outside === 0 ? 'text-slate-600' : r.is_wild ? 'text-fuchsia-200' : 'text-slate-100'}`}>{r.outside}</div>
                  </div>
                ))}
              </div>
              <div className="text-[10px] text-slate-500 mt-1">大数字=外面还剩几张（精确数）；在谁手上不可知。</div>
              {(cardCount.alerts || []).length > 0 && (
                <div className="mt-1.5 flex flex-col gap-1">
                  {cardCount.alerts.map((a, i) => (
                    <div key={i} className="text-[10px] leading-snug text-amber-300/90 border-l-2 border-amber-600/60 pl-1.5">{a}</div>
                  ))}
                </div>
              )}
            </>
          )}
        </Section>
      )}

      {/* 教练推荐（初级/中级：具体牌+理由） */}
      {showFullAdvice && (
        <Section title="教练推荐（轮到你了）">
          {!gameStarted ? (
            <div className="text-xs text-slate-500">点「开始游戏」后，每轮到这里会告诉你出什么、为什么。</div>
          ) : !isMyTurn ? (
            <div className="text-xs text-slate-400">等对手出牌…轮到你时这里给推荐。</div>
          ) : adviceLoading ? (
            <div className="flex items-center gap-2 text-xs text-slate-300 py-1">
              <span className="inline-block w-3.5 h-3.5 border-2 border-slate-500 border-t-emerald-400 rounded-full animate-spin" />
              教练思考中…
            </div>
          ) : advice && advice.move_id !== null && advice.move_id !== undefined ? (
            <>
              <div className="text-sm font-bold text-emerald-200">
                建议出：{advice.desc || '（见高亮牌）'}
                {advice.source === 'heuristic' && <span className="text-[10px] text-amber-400 ml-1">（规则兜底）</span>}
              </div>
              <div className="text-xs text-slate-300 mt-1 leading-relaxed">{advice.reason}</div>
              <div className="flex gap-2 mt-2">
                <button
                  onClick={onApplyAdvice}
                  className="flex-1 px-2 py-1.5 rounded-lg bg-emerald-600 hover:bg-emerald-500 text-white text-xs font-bold transition-colors"
                >
                  按建议选牌
                </button>
                <button
                  onClick={onRefreshAdvice}
                  className="px-2 py-1.5 rounded-lg bg-slate-700 hover:bg-slate-600 text-slate-200 text-xs font-semibold transition-colors"
                >
                  换一版
                </button>
              </div>
              <div className="text-[10px] text-slate-500 mt-1">推荐牌已在手牌区绿框高亮；选好后点「出牌」。</div>
            </>
          ) : (
            <div className="text-xs text-slate-500">暂无推荐</div>
          )}
        </Section>
      )}

      {/* 中高级：只给方向，不给具体牌 */}
      {showDirection && (
        <Section title="方向提示（不给具体牌）">
          {!gameStarted ? (
            <div className="text-xs text-slate-500">开局后，轮到你时只提示打法方向，牌自己挑。</div>
          ) : !isMyTurn ? (
            <div className="text-xs text-slate-400">等对手出牌…</div>
          ) : adviceLoading ? (
            <div className="flex items-center gap-2 text-xs text-slate-300 py-1">
              <span className="inline-block w-3.5 h-3.5 border-2 border-slate-500 border-t-emerald-400 rounded-full animate-spin" />
              思考中…
            </div>
          ) : advice && advice.direction ? (
            <>
              <div className="text-sm font-bold text-sky-200 leading-relaxed">{advice.direction}</div>
              <div className="text-[10px] text-slate-500 mt-1.5 leading-relaxed">具体出哪几张，你自己定。切回中级可看具体推荐（下一手生效）。</div>
            </>
          ) : (
            <div className="text-xs text-slate-500">暂无提示</div>
          )}
        </Section>
      )}

      {/* 教学日志（初级/中级） */}
      {showLog && (
        <Section title="教学日志（本局）">
          {coachLog.length === 0 ? (
            <div className="text-xs text-slate-500">你每出一手，这里记一条与建议的对照。</div>
          ) : (
            <div className="flex flex-col gap-1.5 max-h-56 overflow-y-auto">
              {[...coachLog].reverse().map((e, i) => (
                <div key={i} className="text-[11px] leading-snug border-l-2 border-slate-600 pl-2">
                  <div className="flex items-center gap-1.5">
                    <span className="text-slate-500">{e.ts}</span>
                    <span className="font-semibold text-slate-200">你出：{e.played}</span>
                  </div>
                  <div className={e.verdict?.startsWith('✔') ? 'text-emerald-400' : e.verdict?.startsWith('✘') ? 'text-amber-400' : 'text-slate-400'}>
                    {e.verdict}
                  </div>
                  {e.note && <div className="text-slate-400">{e.note}</div>}
                </div>
              ))}
            </div>
          )}
        </Section>
      )}

      {onOpenModels && (
        <button
          onClick={onOpenModels}
          className="w-full py-1.5 rounded-lg bg-slate-800/80 hover:bg-slate-700 border border-slate-700 text-[11px] text-slate-300 font-semibold transition-colors"
        >
          🤖 模型设置（换陪玩/教练的大脑）
        </button>
      )}
      <div className="text-[10px] text-slate-600 text-center pb-1">
        基于开源 ai-guandan 改造 · 本地私人陪练
      </div>
    </div>
  )
}