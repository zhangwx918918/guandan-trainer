// handOrder.js 纯函数单测
import { describe, it, expect } from 'vitest'
import { reconcileHandOrder, moveCardsToEdge, cardsWithKeys, computeRowSplit, rowSlotToFlatIndex, sortHandByRankDesc, sortHandPreservingEdges } from './handOrder'

describe('reconcileHandOrder', () => {
  it('无用户排列时返回服务器顺序', () => {
    expect(reconcileHandOrder([], ['a', 'b', 'c'])).toEqual(['a', 'b', 'c'])
    expect(reconcileHandOrder(undefined, ['a', 'b'])).toEqual(['a', 'b'])
  })

  it('保留用户相对顺序（集合一致）', () => {
    expect(reconcileHandOrder(['c', 'a', 'b'], ['a', 'b', 'c'])).toEqual(['c', 'a', 'b'])
  })

  it('出牌后剔除已出卡，剩余保持相对顺序', () => {
    // 用户排成 [b,a,c,d]，服务器出掉 a → 剩余 [b,c,d]
    expect(reconcileHandOrder(['b', 'a', 'c', 'd'], ['b', 'c', 'd'])).toEqual(['b', 'c', 'd'])
  })

  it('新出现的卡按服务器顺序追加到尾部', () => {
    // 用户排成 [a,b]，服务器补进 c,d → [a,b,c,d]
    expect(reconcileHandOrder(['a', 'b'], ['a', 'b', 'c', 'd'])).toEqual(['a', 'b', 'c', 'd'])
  })

  it('手牌被整体替换时退化为服务器顺序（重置）', () => {
    // 用户老牌 [a,b,c] 全被换成 [x,y,z] → 服务器顺序
    expect(reconcileHandOrder(['a', 'b', 'c'], ['x', 'y', 'z'])).toEqual(['x', 'y', 'z'])
  })

  it('空服务器手牌返回空', () => {
    expect(reconcileHandOrder(['a', 'b'], [])).toEqual([])
  })

  it('非数组输入安全返回', () => {
    expect(reconcileHandOrder(null, null)).toEqual([])
    expect(reconcileHandOrder(['a'], null)).toEqual(['a'])
  })
})

describe('moveCardsToEdge（理牌）', () => {
  const hand = ['C3-0', 'C4-0', 'C5-0', 'C6-0', 'C7-0', 'D8-0', 'S9-0', 'H9-0']
  const straightFlush = ['C3-0', 'C4-0', 'C5-0', 'C6-0', 'C7-0']

  it('选中的同花顺整体放到最左边，其余顺序不变', () => {
    const mixed = ['D8-0', 'C3-0', 'C4-0', 'C5-0', 'C6-0', 'C7-0', 'S9-0', 'H9-0']
    expect(moveCardsToEdge(mixed, mixed, straightFlush, 'left')).toEqual([
      'C3-0', 'C4-0', 'C5-0', 'C6-0', 'C7-0', 'D8-0', 'S9-0', 'H9-0',
    ])
  })

  it('选中的牌放到最右边，并保留组内相对顺序', () => {
    expect(moveCardsToEdge(hand, hand, ['D8-0', 'S9-0', 'H9-0'], 'right')).toEqual([
      'C3-0', 'C4-0', 'C5-0', 'C6-0', 'C7-0', 'D8-0', 'S9-0', 'H9-0',
    ])
    expect(moveCardsToEdge(hand, hand, ['H9-0', 'D8-0'], 'right')).toEqual([
      'C3-0', 'C4-0', 'C5-0', 'C6-0', 'C7-0', 'S9-0', 'D8-0', 'H9-0',
    ])
  })

  it('空选择不改变顺序', () => {
    expect(moveCardsToEdge(hand, hand, [], 'left')).toEqual(hand)
  })
})

describe('sortHandByRankDesc（自动理牌）', () => {
  it('自动理牌保留已理到左/右的牌组', () => {
    const hand = ['C3-0', 'D15-0', 'J21-0', 'S14-0', 'C8-0', 'H8-0', 'D4-0']
    const left = ['C3-0']
    const right = ['D4-0']
    const out = sortHandPreservingEdges(hand, hand, left, right)
    expect(out[0]).toBe('C3-0')
    expect(out[out.length - 1]).toBe('D4-0')
    expect(out.slice(1, -1)).toEqual(['J21-0', 'S14-0', 'H8-0', 'C8-0', 'D15-0'])
  })

  it('按 大王 小王 A K ... 2 排列，同点数集中', () => {
    const hand = ['D15-0', 'C8-0', 'J21-0', 'S14-0', 'H8-0', 'D3-1', 'J20-1', 'C3-0']
    expect(sortHandByRankDesc(hand)).toEqual([
      'J21-0', 'J20-1', 'S14-0', 'H8-0', 'C8-0', 'D3-1', 'C3-0', 'D15-0',
    ])
  })
})

describe('cardsWithKeys', () => {
  it('生成稳定唯一 key', () => {
    expect(cardsWithKeys(['a', 'b', 'c'])).toEqual([
      { id: 'a', key: 'a-0' },
      { id: 'b', key: 'b-1' },
      { id: 'c', key: 'c-2' },
    ])
  })

  it('重复 id 去重', () => {
    const out = cardsWithKeys(['a', 'a', 'b'])
    expect(out.map(o => o.id)).toEqual(['a', 'b'])
    expect(new Set(out.map(o => o.key)).size).toBe(out.length)
  })
})

describe('computeRowSplit / rowSlotToFlatIndex', () => {
  it('half 向上取整', () => {
    expect(computeRowSplit(6)).toBe(3)
    expect(computeRowSplit(3)).toBe(2)
    expect(computeRowSplit(1)).toBe(1)
  })

  it('row0 映射到前 half，row1 映射到后 half', () => {
    const half = computeRowSplit(5) // 3
    expect(rowSlotToFlatIndex(0, 0, half)).toBe(0)
    expect(rowSlotToFlatIndex(0, 2, half)).toBe(2)
    expect(rowSlotToFlatIndex(1, 0, half)).toBe(3)
    expect(rowSlotToFlatIndex(1, 2, half)).toBe(5)
  })
})
