import React, { useEffect, useState } from 'react'
import { PLAYER_DISPLAY_NAMES } from '../lib/playerNames'

const pname = (p) => PLAYER_DISPLAY_NAMES[p] || p
const LEVEL_LABELS = ['3','4','5','6','7','8','9','10','J','Q','K','A']
const levelLabel = (r) => {
  if (Number(r) === 15 || Number(r) === 2) return '2'
  const i = Number(r) - 3
  return LEVEL_LABELS[i] || String(r)
}
const fmtTime = (ts) => {
  try { return new Date(ts * 1000).toLocaleString('zh-CN', { hour12: false }) } catch (_) { return '' }
}

export default function ReplayListModal({ open, onClose, onSelect }) {
  const [items, setItems] = useState([])
  const [loading, setLoading] = useState(false)
  const [error, setError] = useState('')
  const [importing, setImporting] = useState(false)
  const [importError, setImportError] = useState('')

  const onImportFile = async (e) => {
    const file = e.target.files && e.target.files[0]
    e.target.value = ''
    if (!file) return
    setImporting(true); setImportError('')
    try {
      const text = await file.text()
      const res = await fetch('/api/replays/import', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ pbn: text }),
      })
      const d = await res.json().catch(() => ({}))
      if (!res.ok) throw new Error(d.detail || `HTTP ${res.status}`)
      if (onSelect && d.game_id) onSelect(d.game_id)
    } catch (err) {
      setImportError(err?.message || 'PBN 导入失败')
    } finally {
      setImporting(false)
    }
  }

  useEffect(() => {
    if (!open) return
    let cancelled = false
    setLoading(true); setError('')
    fetch('/api/replays')
      .then(async (r) => {
        if (!r.ok) throw new Error(`HTTP ${r.status}`)
        return r.json()
      })
      .then((d) => { if (!cancelled) setItems(d.replays || []) })
      .catch((e) => { if (!cancelled) setError(e?.message || '读取历史牌局失败') })
      .finally(() => { if (!cancelled) setLoading(false) })
    return () => { cancelled = true }
  }, [open])

  if (!open) return null

  return (
    <div className="fixed inset-0 z-[10002] flex items-center justify-center bg-black/75 backdrop-blur-md p-3" onClick={onClose}>
      <div className="w-full max-w-2xl max-h-[86vh] overflow-hidden bg-slate-900 border border-slate-600/60 rounded-2xl shadow-2xl text-slate-200 flex flex-col"
        onClick={e => e.stopPropagation()}>
        <div className="flex items-center justify-between px-4 py-3 border-b border-slate-700">
          <div>
            <h2 className="text-lg font-extrabold text-sky-300">📂 历史复盘</h2>
            <div className="text-[11px] text-slate-400 mt-0.5">已存盘的牌局，点击即可调出逐手复盘</div>
          </div>
          <div className="flex items-center gap-2">
            <label className={`px-3 py-1.5 rounded-full text-xs font-bold cursor-pointer ${importing ? 'bg-slate-700 text-slate-400' : 'bg-emerald-600 hover:bg-emerald-500 text-white'}`}>
              {importing ? '导入中…' : '⬆ 导入 PBN'}
              <input type="file" accept=".pbn,.txt,text/plain" className="hidden" onChange={onImportFile} disabled={importing} />
            </label>
            <button onClick={onClose} className="px-2 py-1 rounded-lg bg-slate-700 hover:bg-slate-600 text-sm">✕</button>
          </div>
        </div>
        {importError && <div className="px-4 py-2 text-xs text-red-400 border-b border-slate-700">导入失败：{importError}</div>}

        {loading && <div className="p-8 text-center text-sm text-slate-400">读取历史牌局中…</div>}
        {error && <div className="p-6 text-center text-sm text-red-400">读取失败：{error}</div>}
        {!loading && !error && items.length === 0 && (
          <div className="p-8 text-center text-sm text-slate-500">还没有存盘的牌局，先打完一局吧。</div>
        )}

        {!loading && !error && items.length > 0 && (
          <div className="overflow-y-auto p-3 space-y-2">
            {items.map((it) => (
              <div key={it.game_id} className="rounded-xl border border-slate-700 bg-slate-800/50 p-3 flex flex-wrap items-center gap-2">
                <div className="flex-1 min-w-[180px]">
                  <div className="text-sm font-semibold text-slate-100">
                    {it.result_type || '牌局'} · 级牌 {levelLabel(it.level_rank)}
                    <span className="ml-2 text-[11px] text-slate-400 font-normal">{fmtTime(it.saved_at)}</span>
                  </div>
                  <div className="text-[11px] text-slate-400 mt-1">
                    {it.moves} 手 · {(it.rank_order || []).slice(0, 2).map(pname).join(' / ') || '—'}
                    {it.scores && Object.keys(it.scores).length > 0 && (
                      <span className="ml-2">
                        {Object.entries(it.scores).map(([p, v]) => `${pname(p)} ${v}`).join(' · ')}
                      </span>
                    )}
                  </div>
                  <div className="text-[10px] text-slate-500 mt-1 truncate">ID: {it.game_id}</div>
                </div>
                <button
                  onClick={() => onSelect && onSelect(it.game_id)}
                  className="px-3 py-1.5 rounded-full bg-sky-600 hover:bg-sky-500 text-white text-xs font-bold"
                >
                  复盘
                </button>
                <a
                  href={`/api/replays/${encodeURIComponent(it.game_id)}/pbn`}
                  className="px-3 py-1.5 rounded-full bg-slate-700 hover:bg-slate-600 text-slate-100 text-xs font-bold"
                  download
                >
                  ⬇ PBN
                </a>
              </div>
            ))}
          </div>
        )}
      </div>
    </div>
  )
}
