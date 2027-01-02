// 三家手牌牌背 + 记牌标记（本地陪练版，2026-12-09）
//  Users 需求：其余三家手牌都显示背面；推算某家会有什么牌时可以标记，
//  标记分两种：绝对（确定有）= 绿框实线；可能（推测有）= 黄框虚线。
//  标记精确到具体牌（花色 + 点数），标记后牌背翻成正面小牌显示。
//
//  数据由 App 以 props 传入（按 game_id 存 localStorage），本组件只做展示与回调。
import React, { useState } from 'react'
import { createPortal } from 'react-dom'

export const SUITS = [
  { key: 'H', char: '♥', label: '红桃', red: true },
  { key: 'D', char: '♦', label: '方片', red: true },
  { key: 'S', char: '♠', label: '黑桃', red: false },
  { key: 'C', char: '♣', label: '梅花', red: false },
  { key: 'J', char: '🃏', label: '王', red: false },
]

export const RANKS = [
  { key: 3, label: '3' }, { key: 4, label: '4' }, { key: 5, label: '5' },
  { key: 6, label: '6' }, { key: 7, label: '7' }, { key: 8, label: '8' },
  { key: 9, label: '9' }, { key: 10, label: '10' }, { key: 11, label: 'J' },
  { key: 12, label: 'Q' }, { key: 13, label: 'K' }, { key: 14, label: 'A' },
  { key: 15, label: '2' }, { key: 20, label: '小王' }, { key: 21, label: '大王' },
]

export function rankLabel(r) {
  return RANKS.find(x => x.key === r)?.label || String(r)
}

// 牌背：纯 CSS 格纹，不依赖图片资源（本地陪练版放大，便于看清张数）
function CardBack() {
  return (
    <div
      title="点此推算并标记这家手牌"
      className="opp-card-back relative w-7 h-10 sm:w-8 sm:h-11 rounded-[3px] border border-sky-300/60 shadow-md shrink-0"
      style={{
        background: 'repeating-linear-gradient(45deg, #13365e 0 4px, #1b4b80 4px 8px)',
      }}
    >
      <div className="absolute inset-[3px] rounded-[2px] border border-sky-200/30" />
    </div>
  )
}

// 已标记的牌：翻成正面（绿框实线=绝对，黄框虚线=可能）
function MarkedCard({ mark, onRemove }) {
  const suit = SUITS.find(s => s.key === mark.suit) || SUITS[0]
  const absent = mark.certainty === 'absent'
  const sure = mark.certainty === 'sure'
  return (
    <button
      type="button"
      onClick={() => onRemove && onRemove(mark.id)}
      title={`${mark.label} · ${absent ? '确定没有' : (sure ? '绝对有（确定）' : '可能有（推测）')} — 点此删除`}
      className={`relative w-7 h-10 sm:w-8 sm:h-11 rounded-[3px] bg-slate-50 flex flex-col items-center justify-center shrink-0 border-2 shadow-lg transition-transform hover:-translate-y-1 ${
        absent
          ? 'border-rose-500 ring-1 ring-rose-500/60 opacity-80'
          : (sure ? 'border-emerald-400 ring-1 ring-emerald-400/60' : 'border-amber-400 border-dashed ring-1 ring-amber-400/50')
      }`}
      style={{ marginLeft: '-6px' }}
    >
      <span className={`text-[11px] sm:text-xs font-extrabold leading-none ${absent ? 'text-slate-400 line-through' : (suit.red ? 'text-red-600' : 'text-slate-900')}`}>{rankLabel(mark.rank)}</span>
      <span className={`text-sm sm:text-base leading-none ${absent ? 'text-slate-400 line-through' : (suit.red ? 'text-red-600' : 'text-slate-900')}`}>{suit.char}</span>
      {absent && <span className="absolute -top-1.5 -right-1.5 bg-rose-600 text-white text-[9px] leading-none px-1 py-0.5 rounded-full font-black">无</span>}
    </button>
  )
}

export default function OpponentCards({ player, playerLabel, count = 0, marks = [], onAddMark, onRemoveMark, disabled = false }) {
  const [editorOpen, setEditorOpen] = useState(false)
  const [editorPos, setEditorPos] = useState({ top: 0, left: 0 })
  const [suit, setSuit] = useState('H')
  const [rank, setRank] = useState(3)
  const [certainty, setCertainty] = useState('sure')

  // 显示真实剩余张数（本地陪练版）：每行最多 12 张，重叠扇排，超出换行。
  // 这样牌背张数 == 实际剩余数，玩家可直接数牌记牌；不再封顶 10 张导致「张数不对」。
  const presentMarks = marks.filter(m => m.certainty !== 'absent')
  const backCount = Math.max(0, (count || 0) - presentMarks.length)
  const PER_ROW = 12
  const backRows = []
  for (let i = 0; i < backCount; i += PER_ROW) {
    backRows.push(backCount - i <= PER_ROW ? backCount - i : PER_ROW)
  }

  const submit = () => {
    if (!onAddMark) return
    const s = SUITS.find(x => x.key === suit) || SUITS[0]
    const r = rankLabel(rank)
    onAddMark({
      suit,
      rank,
      label: suit === 'J' ? r : `${s.label}${r}`,
      certainty,
    })
    setEditorOpen(false)
  }

  return (
    <div className="flex flex-col items-center gap-0.5">
      {/* 牌背区：按真实张数分行铺开 + 已翻开的标记牌 */}
      <div className="flex flex-col items-center justify-center gap-0.5">
        {backRows.map((rowCount, r) => (
          <div key={`row${r}`} className="flex items-center justify-center" style={{ marginTop: r ? '-14px' : 0 }}>
            {Array.from({ length: rowCount }, (_, i) => (
              <div key={`b${r}-${i}`} className="opp-card-stack-item" style={{ marginLeft: i ? '-24px' : 0 }}>
                <CardBack />
              </div>
            ))}
          </div>
        ))}
        {marks.length > 0 && (
          <div className="flex items-center justify-center" style={{ marginTop: backRows.length ? '-8px' : 0 }}>
            {marks.map(m => <MarkedCard key={m.id} mark={m} onRemove={disabled ? null : onRemoveMark} />)}
          </div>
        )}
        {count === 0 && marks.length === 0 && <span className="text-[10px] text-slate-500">已完牌</span>}
      </div>

      {/* 标记入口 */}
      {!disabled && (
        <button
          type="button"
          onClick={(e) => {
            if (editorOpen) { setEditorOpen(false); return; }
            const rect = e.currentTarget.getBoundingClientRect();
            const left = Math.min(Math.max(rect.left + rect.width / 2, 124), window.innerWidth - 124);
            const top = Math.min(rect.bottom + 8, Math.max(8, window.innerHeight - 230));
            setEditorPos({ top, left });
            setEditorOpen(true);
          }}
          className="mt-0.5 px-1.5 py-[1px] rounded-md bg-slate-800/90 border border-slate-600 text-[9px] sm:text-[10px] text-slate-300 hover:bg-slate-700 hover:text-emerald-300 font-semibold whitespace-nowrap"
          title="推算这家手上有什么/没有什么牌，标记下来"
        >
          {editorOpen ? '✕ 收起' : '✎ 标记手牌'}
        </button>
      )}

      {/* 标记编辑器：portal 到 body，避免被积分/牌桌 stacking context 遮住 */}
      {editorOpen && !disabled && createPortal(
        <div
          className="fixed w-[228px] bg-slate-900 border border-emerald-600/60 rounded-xl shadow-2xl p-2 text-slate-200"
          style={{ top: editorPos.top, left: editorPos.left, transform: 'translateX(-50%)', zIndex: 10020 }}
          onClick={e => e.stopPropagation()}>
          <div className="text-[11px] font-bold text-emerald-300 mb-1.5 text-center">
            推算「{playerLabel}」手牌：
          </div>
          <div className="flex flex-wrap gap-1 justify-center mb-1.5">
            {SUITS.map(s => (
              <button key={s.key} onClick={() => setSuit(s.key)}
                className={`px-1.5 py-0.5 rounded text-[10px] border ${suit === s.key ? 'bg-emerald-600 border-emerald-400 text-white' : 'bg-slate-800 border-slate-600 text-slate-300'}`}>
                <span className={s.red ? 'text-red-400' : ''}>{s.char}</span> {s.label}
              </button>
            ))}
          </div>
          <div className="flex flex-wrap gap-1 justify-center mb-1.5 max-h-[76px] overflow-y-auto">
            {RANKS.map(r => (
              <button key={r.key} onClick={() => setRank(r.key)}
                className={`px-1.5 py-0.5 rounded text-[10px] border ${rank === r.key ? 'bg-emerald-600 border-emerald-400 text-white' : 'bg-slate-800 border-slate-600 text-slate-300'}`}>
                {r.label}
              </button>
            ))}
          </div>
          <div className="flex gap-1 mb-1.5">
            <button onClick={() => setCertainty('sure')}
              className={`flex-1 py-1 rounded text-[10px] font-bold border ${certainty === 'sure' ? 'bg-emerald-600 border-emerald-400 text-white' : 'bg-slate-800 border-slate-600 text-slate-400'}`}>
              绝对有（绿实线）
            </button>
            <button onClick={() => setCertainty('maybe')}
              className={`flex-1 py-1 rounded text-[10px] font-bold border ${certainty === 'maybe' ? 'bg-amber-600 border-amber-400 text-white' : 'bg-slate-800 border-slate-600 text-slate-400'}`}>
              可能有（黄虚线）
            </button>
            <button onClick={() => setCertainty('absent')}
              className={`flex-1 py-1 rounded text-[10px] font-bold border ${certainty === 'absent' ? 'bg-rose-700 border-rose-400 text-white' : 'bg-slate-800 border-slate-600 text-slate-400'}`}>
              没有（红框）
            </button>
          </div>
          <button onClick={submit}
            className="w-full py-1 rounded-lg bg-emerald-600 hover:bg-emerald-500 text-white text-[11px] font-bold">
            {certainty === 'absent' ? '标记没有这张牌' : '标记这张牌'}
          </button>
        </div>,
        document.body
      )}
    </div>
  )
}
