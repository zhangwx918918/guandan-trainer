// 模型设置弹窗（本地陪练版，2026-12-09）：
// 给三个陪玩 AI（对家/左家/右家）和教练分别挑选「大脑」。
// 三陪玩默认 local-script（脚本机器人，不接大模型、秒出），随时可切回任一模型；
// 教练仍走大模型（设为脚本时实时推荐不可用）。
// 清单来自 GET /api/models，保存 POST /api/models 立即生效并持久化。
import React, { useEffect, useState } from 'react'

const ROLES = [
  { key: 'PartnerBot', label: '对家（队友）', color: 'text-sky-300' },
  { key: 'LeftBot', label: '左家（对手）', color: 'text-rose-300' },
  { key: 'RightBot', label: '右家（对手）', color: 'text-rose-300' },
  { key: 'COACH', label: '教练（复盘/回退）', color: 'text-emerald-300' },
]

export default function ModelSettingsModal({ open, onClose }) {
  const [available, setAvailable] = useState([])
  const [selection, setSelection] = useState({})
  const [loading, setLoading] = useState(false)
  const [saving, setSaving] = useState(false)
  const [savedTip, setSavedTip] = useState('')
  const [error, setError] = useState('')

  useEffect(() => {
    if (!open) return
    setSavedTip(''); setError('')
    setLoading(true)
    fetch('/api/models')
      .then(r => r.json())
      .then(d => {
        setAvailable(d.available || [])
        setSelection(d.current || {})
      })
      .catch(() => setError('读取模型配置失败，请确认后端已启动'))
      .finally(() => setLoading(false))
  }, [open])

  if (!open) return null

  const save = async () => {
    setSaving(true); setError(''); setSavedTip('')
    try {
      const res = await fetch('/api/models', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ selection }),
      })
      if (!res.ok) throw new Error(`HTTP ${res.status}`)
      const d = await res.json()
      setSelection(d.current || selection)
      setSavedTip('已保存，立即生效（下一手出牌就用新模型）')
    } catch (e) {
      setError('保存失败：' + (e.message || e))
    } finally {
      setSaving(false)
    }
  }

  const setAll = (modelId) => {
    const next = {}
    ROLES.forEach(r => { next[r.key] = modelId })
    setSelection(next)
  }

  return (
    <div
      className="fixed inset-0 z-[10000] flex items-center justify-center bg-black/70 backdrop-blur-md p-3 sm:p-4"
      onClick={onClose}
    >
      <div
        className="w-full max-w-lg max-h-[85vh] overflow-y-auto bg-slate-900 border border-slate-600/60 rounded-2xl shadow-2xl p-4 sm:p-5 text-slate-200"
        onClick={e => e.stopPropagation()}
      >
        <div className="flex items-center justify-between mb-3">
          <h2 className="text-lg font-extrabold text-emerald-300">🤖 模型设置</h2>
          <button onClick={onClose} className="px-2 py-1 rounded-lg bg-slate-700 hover:bg-slate-600 text-sm">✕</button>
        </div>

        <p className="text-xs text-slate-400 mb-3 leading-relaxed">
          三个陪玩默认用「脚本·中级」（本地策略、秒出、不耗 API）；脚本角色可选初级 / 中级 / 高级，
          也可以随时切回大模型。实时教练推荐优先用 Polaris（本地），COACH 模型负责失败回退和赛后复盘。
          保存后立即生效，选择会记住（重启后端也在）。
        </p>

        {loading ? (
          <div className="text-sm text-slate-400 py-6 text-center">读取中…</div>
        ) : (
          <>
            {ROLES.map(r => (
              <div key={r.key} className="mb-3">
                <div className={`text-sm font-bold mb-1 ${r.color}`}>{r.label}</div>
                <select
                  value={selection[r.key] || ''}
                  onChange={e => setSelection({ ...selection, [r.key]: e.target.value })}
                  className="w-full px-2.5 py-2 rounded-lg bg-slate-800 border border-slate-600 text-sm text-slate-100 focus:border-emerald-500 outline-none"
                >
                  {/* 当前值不在清单里（例如 .env 自定义）时也要能显示 */}
                  {selection[r.key] && !available.some(m => m.id === selection[r.key]) && (
                    <option value={selection[r.key]}>{selection[r.key]}（自定义）</option>
                  )}
                  {available.map(m => (
                    <option key={m.id} value={m.id}>{m.label} — {m.note}</option>
                  ))}
                </select>
              </div>
            ))}

            <div className="flex flex-wrap items-center gap-2 mt-1 mb-3">
              <span className="text-xs text-slate-500">一键全设为：</span>
              <button
                onClick={() => setAll('local-script-beginner')}
                className="px-2 py-1 rounded-md bg-slate-800 hover:bg-slate-700 border border-slate-600 text-[11px]"
              >
                脚本·初级
              </button>
              <button
                onClick={() => setAll('local-script')}
                className="px-2 py-1 rounded-md bg-slate-800 hover:bg-slate-700 border border-slate-600 text-[11px]"
              >
                脚本·中级（默认）
              </button>
              <button
                onClick={() => setAll('local-script-advanced')}
                className="px-2 py-1 rounded-md bg-slate-800 hover:bg-slate-700 border border-slate-600 text-[11px]"
              >
                脚本·高级
              </button>
              <button
                onClick={() => setAll('nvidia/nemotron-3-nano-omni-30b-a3b-reasoning')}
                className="px-2 py-1 rounded-md bg-slate-800 hover:bg-slate-700 border border-slate-600 text-[11px]"
              >
                Nano Omni（稳）
              </button>
              <button
                onClick={() => setAll('nvidia/nemotron-3.5-bolt-e4b')}
                className="px-2 py-1 rounded-md bg-slate-800 hover:bg-slate-700 border border-slate-600 text-[11px]"
              >
                Bolt（快）
              </button>
            </div>

            {error && <div className="text-xs text-red-400 mb-2">{error}</div>}
            {savedTip && <div className="text-xs text-emerald-400 mb-2">✔ {savedTip}</div>}

            <button
              onClick={save}
              disabled={saving}
              className="w-full py-2.5 rounded-xl bg-emerald-600 hover:bg-emerald-500 disabled:opacity-50 text-white font-bold text-sm transition-colors"
            >
              {saving ? '保存中…' : '保存并生效'}
            </button>

            <p className="text-[10px] text-slate-500 mt-2 leading-relaxed">
              提示：脚本机器人不联网、不耗 API、出牌秒级，适合日常练习；
              初级 CodexBot、中级 Master v4、高级 Polaris；出牌秒级，适合日常练习。
              实时教练推荐优先用 Polaris，COACH 模型只做回退和复盘。
            </p>
          </>
        )}
      </div>
    </div>
  )
}