import React from 'react'
import { PLAYER_DISPLAY_NAMES } from '../lib/playerNames'

const pname = (p) => PLAYER_DISPLAY_NAMES[p] || p

// 复盘逐手教练提示：当前复盘指针落在有偏离的决策上时显示。
export default function ReplayCoachBanner({ decision, loading, error }) {
  if (loading) {
    return (
      <div className="w-full text-center text-[11px] text-slate-400 py-1">
        <span className="inline-block w-3 h-3 border-2 border-slate-500 border-t-emerald-400 rounded-full animate-spin mr-1.5 align-middle" />
        全明手教练准备中…
      </div>
    )
  }
  if (error) return null
  if (!decision || decision.same) return null
  const critical = !!decision.critical
  return (
    <div className={`w-full rounded-xl border px-3 py-2 text-xs sm:text-sm ${critical ? 'border-rose-600/70 bg-rose-950/40 text-rose-100' : 'border-amber-600/60 bg-amber-950/30 text-amber-100'}`}>
      <div className="flex flex-wrap items-center gap-x-2 gap-y-1">
        <span className="font-bold">{critical ? '🔴 教练指出' : '🟡 教练提示'}</span>
        <span className="font-semibold">{pname(decision.player)}</span>
        <span>这手实际：{decision.actual_desc || 'PASS'}</span>
        <span className="text-emerald-300">Polaris 参考：{decision.recommended_desc || 'PASS'}</span>
        <span className="opacity-80">分差 {Number(decision.score_gap || 0).toFixed(2)}</span>
      </div>
      <div className="text-[10px] opacity-70 mt-1">
        全明手参考线，仅指出偏离；不同风格不一定是错。
      </div>
    </div>
  )
}
