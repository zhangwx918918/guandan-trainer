// 复盘轮转折叠 helper 单测：replaySkipTarget / replayPrevTarget
import { describe, it, expect } from 'vitest'
import { replaySkipTarget, replayPrevTarget, buildReplayRoundMoves, buildCircleDisplay, applyReplayScrub } from './gameInit'

const PLAY = (player, desc) => ({ player, action: 'PLAY', desc, cards: [desc] })
const PASS = (player) => ({ player, action: 'PASS' })
const ROUND_END = (winner) => ({ action: 'ROUND_END', winner })

// 一手完整轮次：User 出对子 → 三 PASS → ROUND_END
const roundUserWins = [
  PLAY('User', '对K'),
  PASS('RightBot'),
  PASS('PartnerBot'),
  PASS('LeftBot'),
  ROUND_END('User'),
  PLAY('User', '一张3'), // 下一轮首发
]

describe('replaySkipTarget', () => {
  it('空 history 返回 -1', () => {
    expect(replaySkipTarget([], 0)).toBe(-1)
  })

  it('轮末 PASS 尾巴折叠到下一轮首发', () => {
    // 停在 PASS 串上时，若整段 PASS 以 ROUND_END 收尾（= 前一手 PLAY 是轮末赢家手），
    // 折叠到下一轮首发（跳过 PASS 与 ROUND_END）。
    expect(replaySkipTarget(roundUserWins, 2)).toBe(5)
    expect(replaySkipTarget(roundUserWins, 3)).toBe(5)
  })

  it('停在 ROUND_END 上跳到下一手', () => {
    // index=4（ROUND_END）→ 一张3 (index 5)
    expect(replaySkipTarget(roundUserWins, 4)).toBe(5)
  })

  it('中途 PASS（后面还有人出牌）照常停靠', () => {
    const seq = [PLAY('User', '一张4'), PASS('RightBot'), PLAY('RightBot', '一张5')]
    expect(replaySkipTarget(seq, 1)).toBe(1) // 非轮末尾巴 → 正常停靠 PASS
  })

  it('PLAY 停靠（不进尾部折叠）', () => {
    expect(replaySkipTarget(roundUserWins, 0)).toBe(0) // 轮末赢家手本身仍要展示
  })

  it('到末尾后钳制在最后一手', () => {
    const seq = [PLAY('User', '一张4'), ROUND_END('User')]
    expect(replaySkipTarget(seq, 1)).toBe(1) // ROUND_END 越过末尾 → 落回最后下标
  })
})

describe('replayPrevTarget', () => {
  it('找前一个 PLAY', () => {
    const seq = [PLAY('User', '一张4'), PASS('RightBot'), PLAY('RightBot', '一张5')]
    expect(replayPrevTarget(seq, 2)).toBe(0)
    expect(replayPrevTarget(seq, 1)).toBe(0)
  })

  it('空 history 返回 -1', () => {
    expect(replayPrevTarget([], 0)).toBe(-1)
  })

  it('已在第一手时返回 -1', () => {
    const seq = [PLAY('User', '一张4')]
    expect(replayPrevTarget(seq, 0)).toBe(-1)
  })
})

describe('buildReplayRoundMoves（复盘按轮收牌）', () => {
  const round1 = [
    PLAY('User', '对K'),
    PASS('RightBot'),
    PASS('PartnerBot'),
    PASS('LeftBot'),
    ROUND_END('User'),
  ]
  const round2 = [
    PLAY('User', '一张3'),
    PASS('RightBot'),
    PASS('PartnerBot'),
    PASS('LeftBot'),
    ROUND_END('User'),
  ]

  it('ROUND_END 清空四家本轮的牌', () => {
    const mapped = buildReplayRoundMoves([...round1, ...round2])
    expect(mapped.User).toEqual([])
    expect(mapped.RightBot).toEqual([])
    expect(mapped.PartnerBot).toEqual([])
    expect(mapped.LeftBot).toEqual([])
  })

  it('ROUND_END 之后只显示新一轮的牌', () => {
    const mapped = buildReplayRoundMoves([...round1, PLAY('User', '一张3')])
    expect(mapped.User).toHaveLength(1)
    expect(mapped.User[0].desc).toBe('一张3')
    expect(mapped.RightBot).toEqual([])
  })

  it('PASS 不占桌面', () => {
    const mapped = buildReplayRoundMoves([PLAY('User', '对K'), PASS('RightBot')])
    expect(mapped.User).toHaveLength(1)
    expect(mapped.RightBot).toEqual([])
  })

  it('空或非 history 返回空桌', () => {
    expect(buildReplayRoundMoves([])).toEqual({ User: [], RightBot: [], PartnerBot: [], LeftBot: [] })
    expect(buildReplayRoundMoves(null).User).toEqual([])
  })
})

describe('buildCircleDisplay（当前一圈、所有出牌保留、三家 PASS 后收牌）', () => {
  const circle1 = [
    PLAY('User', '对K'),
    PASS('RightBot'),
    PASS('PartnerBot'),
    PASS('LeftBot'),
  ]
  const circle2 = [
    PLAY('PartnerBot', '一张4'),
    PASS('User'),
    PASS('LeftBot'),
    PASS('RightBot'),
  ]
  const circle3 = [
    PLAY('User', '一张5'),
    PASS('RightBot'),
    PASS('PartnerBot'),
  ]

  it('新圈从新圈第一家出牌开始，旧圈全部清掉', () => {
    const mapped = buildCircleDisplay([...circle1, ...circle2, ...circle3])
    expect(mapped.User).toHaveLength(1)
    expect(mapped.User[0].action).toBe('PLAY')
    expect(mapped.User[0].desc).toBe('一张5')
    expect(mapped.RightBot[0].action).toBe('PASS')
    expect(mapped.RightBot[0].cards).toEqual([])
    expect(mapped.PartnerBot[0].action).toBe('PASS')
    expect(mapped.PartnerBot[0].cards).toEqual([])
    expect(mapped.LeftBot).toEqual([])
  })

  it('同一圈内每家打过的牌全部保留，不被后面的牌覆盖', () => {
    const history = [
      PLAY('User', '对K'),
      PASS('RightBot'),
      PASS('PartnerBot'),
      PLAY('LeftBot', '一张6'),
      PASS('User'),
      PASS('RightBot'),
    ]
    const mapped = buildCircleDisplay(history)
    expect(mapped.User).toHaveLength(2)
    expect(mapped.User[0]).toMatchObject({ action: 'PLAY', desc: '对K', cards: ['对K'] })
    expect(mapped.User[1]).toMatchObject({ action: 'PASS', cards: [] })
    expect(mapped.LeftBot).toHaveLength(1)
    expect(mapped.LeftBot[0]).toMatchObject({ action: 'PLAY', desc: '一张6', cards: ['一张6'] })
    expect(mapped.RightBot.map(m => m.action)).toEqual(['PASS'])
    expect(mapped.PartnerBot.map(m => m.action)).toEqual(['PASS'])
  })

  it('只 PASS 的家没有牌', () => {
    const history = [
      PLAY('User', '一张3'),
      PASS('RightBot'),
      PASS('PartnerBot'),
    ]
    const mapped = buildCircleDisplay(history)
    expect(mapped.RightBot[0].action).toBe('PASS')
    expect(mapped.RightBot[0].cards).toEqual([])
    expect(mapped.User[0].action).toBe('PLAY')
  })

  it('三家 PASS 后收牌，桌面清空', () => {
    const history = [
      PLAY('User', '对K'),
      PASS('RightBot'),
      PASS('PartnerBot'),
      PASS('LeftBot'),
    ]
    const mapped = buildCircleDisplay(history)
    expect(mapped.User).toEqual([])
    expect(mapped.RightBot).toEqual([])
    expect(mapped.PartnerBot).toEqual([])
    expect(mapped.LeftBot).toEqual([])
  })
})

describe('applyReplayScrub（暂停状态保持）', () => {
  const seq = [
    PLAY('User', '对K'),
    PASS('RightBot'),
    PASS('PartnerBot'),
    PASS('LeftBot'),
    ROUND_END('User'),
    PLAY('User', '一张3'),
    PASS('RightBot'),
    PASS('PartnerBot'),
    PASS('LeftBot'),
    ROUND_END('User'),
  ]

  it('暂停后点「下一张」仍然暂停', () => {
    // 旧实现会在这里强制 setReplayPlaying(true)，导致暂停失效
    expect(applyReplayScrub({
      history: seq, index: 5, mode: 'exact', currentIndex: 4, isPlaying: false,
    })).toEqual({ index: 5, playing: false })
  })

  it('播放中点「下一张」继续播放', () => {
    expect(applyReplayScrub({
      history: seq, index: 5, mode: 'exact', currentIndex: 4, isPlaying: true,
    })).toEqual({ index: 5, playing: true })
  })

  it('上一轮/下一轮也保留暂停/播放状态', () => {
    expect(applyReplayScrub({
      history: seq, index: 3, mode: 'skip', currentIndex: 3, isPlaying: false,
    })).toEqual({ index: 5, playing: false })
    expect(applyReplayScrub({
      history: seq, index: 7, mode: 'prev', currentIndex: 7, isPlaying: false,
    })).toEqual({ index: 5, playing: false })
  })

  it('空 history 保持 -1 与当前状态', () => {
    expect(applyReplayScrub({ history: [], index: 0, mode: 'exact', currentIndex: -1, isPlaying: false }))
      .toEqual({ index: -1, playing: false })
  })
})
