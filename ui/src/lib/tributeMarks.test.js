import { describe, it, expect } from 'vitest'
import { buildTributeAutoMarks, removePlayedMarks } from './tributeMarks'

describe('tribute auto marks', () => {
  it('marks tribute card on receiver and return card on giver', () => {
    const tribute = {
      tributes: [{ from: 'RightBot', to: 'User', card: 'C8-0', label: '♣8' }],
      returns: [{ from: 'User', to: 'RightBot', card: 'D3-0', label: '♦3' }],
    }
    const { marks, added } = buildTributeAutoMarks(tribute, 'g1', {})
    expect(added).toBe(1) // User is own hand, skip; return card goes to RightBot
    expect(marks.User).toBeUndefined()
    expect(marks.RightBot).toHaveLength(1)
    expect(marks.RightBot[0]).toMatchObject({ suit: 'D', rank: 3, label: '♦3', certainty: 'sure' })
  })

  it('marks anti-tribute big jokers per holder', () => {
    const tribute = {
      anti: true,
      big_joker_holders: [
        { player: 'RightBot', count: 1 },
        { player: 'LeftBot', count: 2 },
      ],
    }
    const { marks, added } = buildTributeAutoMarks(tribute, 'g2', {})
    expect(added).toBe(3)
    expect(marks.RightBot.filter(m => m.rank === 21)).toHaveLength(1)
    expect(marks.LeftBot.filter(m => m.rank === 21)).toHaveLength(2)
  })

  it('does not duplicate auto marks on reload', () => {
    const tribute = { anti: true, big_joker_holders: [{ player: 'RightBot', count: 1 }] }
    const first = buildTributeAutoMarks(tribute, 'g3', {})
    const second = buildTributeAutoMarks(tribute, 'g3', first.marks)
    expect(second.added).toBe(0)
    expect(second.marks.RightBot).toHaveLength(1)
  })

  it('removes one big joker mark when that player plays a big joker', () => {
    const marks = {
      RightBot: [
        { id: 'a', suit: 'J', rank: 21, label: '大王', certainty: 'sure' },
        { id: 'b', suit: 'J', rank: 21, label: '大王', certainty: 'sure' },
      ],
    }
    const { marks: next, removed } = removePlayedMarks(marks, 'RightBot', ['J21-0'])
    expect(removed).toBe(1)
    expect(next.RightBot).toHaveLength(1)
  })
})
