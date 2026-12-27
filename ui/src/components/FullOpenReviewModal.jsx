import React, { useEffect, useState } from 'react'
import { PLAYER_DISPLAY_NAMES } from '../lib/playerNames'

const pname = (p) => PLAYER_DISPLAY_NAMES[p] || p

export default function FullOpenReviewModal({
  open, onClose, gameId, token,
  review = null, reviewLoading = false, reviewError = '',
}) {
  const [fetched, setFetched] = useState(null)
  const [loading, setLoading] = useState(false)
  const [error, setError] = useState('')
  const [onlyCritical, setOnlyCritical] = useState(false)

  useEffect(() => {
    if (!open || !gameId || review || reviewLoading) return
    let cancelled = false
    setLoading(true); setError(''); setFetched(null)
    fetch(`/api/${encodeURIComponent(gameId)}/full_open_review?token=${encodeURIComponent(token || '')}`)
      .then(async (r) => {
        if (!r.ok) throw new Error(`HTTP ${r.status}`)
        return r.json()
      })
      .then((d) => { if (!cancelled) setFetched(d) })
      .catch((e) => { if (!cancelled) setError(e?.message || '全明手复盘失败') })
      .finally(() => { if (!cancelled) setLoading(false) })
    return () => { cancelled = true; }
  }, [open, gameId, token, review, reviewLoading])

  if (!open) return null

  const data = review || fetched
  const isLoading = reviewLoading || loading
  const err = reviewError || error
  const decisions = (data?.decisions || []).filter(d => !onlyCritical || d.critical)

  return (
    <div className="fixed inset-0 z-[10001] flex items-center justify-center bg-black/75 backdrop-blur-md p-3" onClick={onClose}>
      <div className="w-full max-w-4xl max-h-[88vh] overflow-hidden bg-slate-900 border border-slate-600/60 rounded-2xl shadow-2xl text-slate-200 flex flex-col"
        onClick={e => e.stopPropagation()}>
        <div className="flex items-center justify-between px-4 py-3 border-b border-slate-700">
          <div>
            <h2 className="text-lg font-extrabold text-emerald-300">🔍 全明手复盘 · Polaris 参考线</h2>
            <div className="text-[11px] text-slate-400 mt-0.5">四家明手；对比每个决策点与实际出牌</div>
          </div>
          <button onClick={onClose} className="px-2 py-1 rounded-lg bg-slate-700 hover:bg-slate-600 text-sm">✕</button>
        </div>

        {isLoading && (
          <div className="p-8 text-center text-slate-300 text-sm">
            <span className="inline-block w-4 h-4 border-2 border-slate-500 border-t-emerald-400 rounded-full animate-spin mr-2" />
            Polaris 正在全明手推演整副牌，约需十几秒…
          </div>
        )}
        {err && <div className="p-6 text-center text-red-400 text-sm">全明手复盘失败：{err}</div>}

        {!isLoading && !err && data && (
          <>
            <div className="px-4 py-3 border-b border-slate-700 overflow-y-auto max-h-[28vh]">
              <div className="text-xs text-slate-400 mb-2">
                评估 {data.evaluated} / {data.total_events} 个事件 · 跳过 {data.skipped}
                {data.worst_player && <span className="ml-2 text-amber-300">偏离最多：{pname(data.worst_player)}</span>}
              </div>
              <div className="grid grid-cols-2 sm:grid-cols-4 gap-2">
                {(data.ranking || []).map(p => {
                  const s = data.players?.[p] || {}
                  return (
                    <div key={p} className="rounded-lg bg-slate-800/80 border border-slate-700 p-2">
                      <div className="text-xs font-bold text-slate-100">{pname(p)}</div>
                      <div className="text-[11px] text-slate-300 mt-1">决策 {s.decisions ?? 0} · 偏离 {s.deviations ?? 0}</div>
                      <div className="text-[11px] text-rose-300">关键 {s.critical ?? 0} · 分差 {Number(s.score_loss || 0).toFixed(1)}</div>
                    </div>
                  )
                })}
              </div>
              <div className="text-[10px] text-slate-500 mt-2 leading-relaxed">{data.note}</div>
            </div>

            <div className="px-4 py-2 flex items-center justify-between border-b border-slate-700">
              <label className="flex items-center gap-1.5 text-xs text-slate-300">
                <input type="checkbox" checked={onlyCritical} onChange={e => setOnlyCritical(e.target.checked)} />
                只看关键偏离
              </label>
              <span className="text-[11px] text-slate-500">共 {decisions.length} 条</span>
            </div>

            <div className="overflow-y-auto flex-1 p-3 space-y-1.5">
              {decisions.length === 0 && <div className="text-center text-xs text-slate-500 py-6">没有符合条件的记录</div>}
              {decisions.map((d, idx) => (
                <div key={`${d.event_index}-${idx}`} className={`rounded-lg border px-2.5 py-2 text-xs ${d.critical ? 'border-rose-700/70 bg-rose-950/20' : d.same ? 'border-emerald-800/50 bg-emerald-950/10' : 'border-slate-700 bg-slate-800/40'}`}>
                  <div className="flex flex-wrap items-center gap-x-2 gap-y-1">
                    <span className="text-slate-500 tabular-nums">#{d.event_index + 1}</span>
                    <span className="font-bold text-slate-100">{pname(d.player)}</span>
                    <span className="text-slate-400">实际：{d.actual_desc || 'PASS'}</span>
                    {!d.same && <span className="text-emerald-300">参考：{d.recommended_desc || 'PASS'}</span>}
                    {d.same && <span className="text-emerald-400">✔ 一致</span>}
                    {!d.same && <span className={d.critical ? 'text-rose-300 font-semibold' : 'text-slate-400'}>分差 {Number(d.score_gap || 0).toFixed(2)}</span>}
                    {d.critical && <span className="px-1.5 py-0.5 rounded bg-rose-700/50 text-rose-200 text-[10px]">关键</span>}
                  </div>
                </div>
              ))}
            </div>
          </>
        )}
      </div>
    </div>
  )
}
