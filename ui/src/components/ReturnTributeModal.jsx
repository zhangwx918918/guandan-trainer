import React, { useEffect, useState } from 'react'
import Card from './Card'

const NAME = { User: '你', RightBot: '右家', PartnerBot: '对家', LeftBot: '左家' }
const LEVEL_LABELS = ['3','4','5','6','7','8','9','10','J','Q','K','A']
const levelLabel = (r) => {
  if (r === null || r === undefined) return '—'
  const n = Number(r)
  if (n === 15 || n === 2) return '2'
  const i = n - 3
  return LEVEL_LABELS[i] || String(r)
}

export default function ReturnTributeModal({ pending, tributeInfo, levelRank, onConfirm, loading = false, error = '' }) {
  const [selected, setSelected] = useState(null)

  useEffect(() => {
    setSelected(null)
  }, [pending?.tribute_card, pending?.to])

  if (!pending) return null
  const tribute = (tributeInfo?.tributes || []).find(t => t.card === pending.tribute_card)
  const candidates = pending.candidates || []
  return (
    <div className="fixed inset-0 z-[10050] flex items-center justify-center bg-black/75 backdrop-blur-sm p-3">
      <div className="bg-slate-800 border-2 border-sky-500 rounded-xl sm:rounded-2xl p-4 sm:p-6 max-w-2xl w-full shadow-2xl">
        <h2 className="text-xl sm:text-2xl font-bold text-sky-300 text-center mb-1">还贡</h2>
        <div className="flex items-center justify-center gap-2 mb-2">
          <span className="px-3 py-1 rounded-full bg-amber-500/20 border border-amber-400/60 text-amber-200 text-sm font-bold">
            当前打 {levelLabel(levelRank)}
          </span>
          <span className="text-xs text-slate-400">红桃 {levelLabel(levelRank)} 是级牌</span>
        </div>
        <p className="text-xs sm:text-sm text-slate-300 text-center mb-3 leading-relaxed">
          你收到 {NAME[pending.from] || pending.from} 的进贡{tribute ? `（${tribute.label}）` : ''}，
          请自己选一张牌还给 <span className="text-amber-300 font-bold">{NAME[pending.to] || pending.to}</span>。
          <br />手牌已全部显示，请直接点选要还的牌。
        </p>
        <div className="flex flex-wrap justify-center items-center gap-2 sm:gap-3 max-h-[50vh] overflow-y-auto p-2 bg-slate-900/40 rounded-lg">
          {candidates.map(cid => (
            <button
              key={cid}
              type="button"
              onClick={() => setSelected(cid)}
              className={`rounded-md p-1 transition-all ${selected === cid ? 'bg-sky-500/40 ring-2 ring-sky-300 -translate-y-1' : 'hover:bg-slate-700/60'}`}
              title="点击选择这张牌"
            >
              <Card id={cid} scale={0.62} />
            </button>
          ))}
        </div>
        {error && <div className="mt-2 text-center text-xs text-rose-400">{error}</div>}
        <div className="mt-4 flex justify-center gap-3">
          <button
            type="button"
            disabled={!selected || loading}
            onClick={() => selected && onConfirm && onConfirm(selected)}
            className="px-5 py-2 rounded-full bg-sky-600 hover:bg-sky-500 disabled:opacity-40 disabled:hover:bg-sky-600 text-white text-sm font-bold"
          >
            {loading ? '还贡中…' : '确认还贡'}
          </button>
        </div>
      </div>
    </div>
  )
}
