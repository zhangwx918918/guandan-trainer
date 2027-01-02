// 桌面端手牌框选：按住左键拖出一个矩形，选中矩形内的牌；
// 若框内牌已经全部选中，则再次框选会取消这些牌。
import { useCallback, useEffect, useRef, useState } from 'react'
import { cardsWithKeys } from '../lib/handOrder'

export function cardsInBox(cards, rectMap, box) {
  if (!box) return []
  const out = []
  for (const item of cardsWithKeys(cards)) {
    const r = rectMap.get(item.key)
    if (!r) continue
    const cx = r.left + r.width / 2
    const cy = r.top + r.height / 2
    const hitX = cx >= box.left && cx <= box.left + box.width
    const hitY = r.bottom >= box.top && r.top <= box.top + box.height
    if (hitX && hitY) {
      out.push(item.id)
    }
  }
  return out
}

export function useBoxSelect({ cards, selected, cardHitRefs, refPrefix = 'd:', onBoxToggle }) {
  const [box, setBox] = useState(null)
  const [active, setActive] = useState(false)
  const boxRef = useRef(null)
  const gestureRef = useRef(null)
  const listenersRef = useRef(null)
  const latest = useRef({ cards, selected, cardHitRefs, refPrefix, onBoxToggle })
  latest.current = { cards, selected, cardHitRefs, refPrefix, onBoxToggle }

  const removeListeners = useCallback(() => {
    const l = listenersRef.current
    if (!l) return
    window.removeEventListener('pointermove', l.move)
    window.removeEventListener('pointerup', l.up)
    window.removeEventListener('pointercancel', l.cancel)
    listenersRef.current = null
  }, [])

  const suppressClick = useCallback(() => {
    const handler = (e) => {
      e.preventDefault()
      e.stopPropagation()
      window.removeEventListener('click', handler, true)
    }
    window.addEventListener('click', handler, true)
    setTimeout(() => window.removeEventListener('click', handler, true), 0)
  }, [])

  const onPointerDown = useCallback((e) => {
    if (e.button !== 0 || e.altKey) return
    const rectMap = new Map()
    const l0 = latest.current
    for (const item of cardsWithKeys(l0.cards)) {
      const node = l0.cardHitRefs?.current?.get(`${l0.refPrefix}${item.key}`)
      if (node) rectMap.set(item.key, node.getBoundingClientRect())
    }
    gestureRef.current = { startX: e.clientX, startY: e.clientY, moved: false, rectMap }
    setActive(true)
    const move = (ev) => {
      const g = gestureRef.current
      if (!g) return
      const dx = ev.clientX - g.startX
      const dy = ev.clientY - g.startY
      if (!g.moved && Math.hypot(dx, dy) <= 6) return
      g.moved = true
      const b = {
        left: Math.min(g.startX, ev.clientX),
        top: Math.min(g.startY, ev.clientY),
        width: Math.abs(dx),
        height: Math.abs(dy),
      }
      boxRef.current = b
      setBox(b)
    }
    const up = (ev) => {
      const g = gestureRef.current
      if (!g) return
      const b = boxRef.current
      if (g.moved && b) {
        suppressClick()
        const l = latest.current
        const ids = cardsInBox(l.cards, g.rectMap, b)
        if (ids.length) {
          const allSelected = ids.every(id => l.selected.includes(id))
          l.onBoxToggle?.(ids, allSelected)
        }
      }
      gestureRef.current = null
      boxRef.current = null
      setBox(null)
      setActive(false)
      removeListeners()
    }
    const cancel = () => {
      gestureRef.current = null
      boxRef.current = null
      setBox(null)
      setActive(false)
      removeListeners()
    }
    listenersRef.current = { move, up, cancel }
    window.addEventListener('pointermove', move)
    window.addEventListener('pointerup', up)
    window.addEventListener('pointercancel', cancel)
  }, [removeListeners, suppressClick])

  useEffect(() => () => removeListeners(), [removeListeners])

  return { box, active, onPointerDown }
}
