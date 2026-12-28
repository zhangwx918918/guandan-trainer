// 3.1 拆分后组件单测：PlayedCardBubble / ReplayHandStrip / ResultModal
import { describe, it, expect, vi } from 'vitest'
import { render, screen } from '@testing-library/react'

// mock Card / SimpleCard，避免依赖真实牌面渲染
vi.mock('./Card', () => ({ default: ({ id, scale }) => <div data-testid="card">{`card:${id}:${scale}`}</div> }))
vi.mock('./SimpleCard', () => ({ default: ({ id, theme }) => <div data-testid="simplecard">{`sc:${id}:${theme}`}</div> }))

import PlayedCardBubble from './PlayedCardBubble'
import ReplayHandStrip from './ReplayHandStrip'
import ResultModal from './ResultModal'
import OpponentCards from './OpponentCards'

describe('PlayedCardBubble', () => {
  it('无 moves 时渲染占位空 div', () => {
    const { container } = render(<PlayedCardBubble moves={[]} />)
    // 空 moves 返回 <div className="h-12 w-1">
    expect(container.querySelector('.h-12.w-1')).toBeTruthy()
  })

  // PASS 现在显示“谁过”，但不占用牌位；若带原牌，保留牌只改文字
  it('PASS 显示“谁过”，不占用桌面牌位', () => {
    render(<PlayedCardBubble moves={[{ action: 'PASS', desc: 'PASS' }]} />)
    expect(screen.getByText('你过')).toBeTruthy()
    expect(screen.queryByText('PASS')).toBeNull()
    expect(screen.queryAllByTestId('card').length).toBe(0)
  })

  it('PASS 保留原来出牌的牌面，文字改为“谁过”', () => {
    render(<PlayedCardBubble moves={[{ action: 'PASS', desc: 'PASS', cards: ['c1'] }]} />)
    expect(screen.getByText('你过')).toBeTruthy()
    expect(screen.getAllByTestId('card').length).toBe(1)
  })

  it('带 cards 的出牌渲染 Card 组件', () => {
    render(<PlayedCardBubble moves={[{ action: 'PLAY', desc: '出牌', cards: ['c1', 'c2'] }]} />)
    expect(screen.getAllByTestId('card').length).toBe(2)
  })

  it('炸弹描述显示高亮样式（含 炸 字）', () => {
    const { container } = render(<PlayedCardBubble moves={[{ action: 'PLAY', desc: '王炸' }]} />)
    expect(container.querySelector('.bg-yellow-900\\/80')).toBeTruthy()
  })

  // 按轮收牌：每家只留本轮最后一手（不再堆叠显示最近 3 条）
  it('显示本轮全部非PASS手（平铺，不只剩最后一手）', () => {
    const moves = [
      { action: 'PLAY', desc: 'A', cards: ['a'] },
      { action: 'PLAY', desc: 'B', cards: ['b'] },
      { action: 'PLAY', desc: 'C', cards: ['c'] },
      { action: 'PLAY', desc: 'D', cards: ['d'] },
    ]
    render(<PlayedCardBubble moves={moves} />)
    expect(screen.getAllByTestId('card').length).toBe(4)
  })

  it('PASS 手不占桌面', () => {
    const moves = [
      { action: 'PLAY', desc: 'A', cards: ['a'] },
      { action: 'PASS', desc: '不出', cards: [] },
    ]
    render(<PlayedCardBubble moves={moves} />)
    expect(screen.getAllByTestId('card').length).toBe(1)
  })

  it('一轮 4 张手横向分 2 排', () => {
    const moves = [1, 2, 3, 4].map(i => ({ action: 'PLAY', desc: `P${i}`, cards: [`c${i}`] }))
    const { container } = render(<PlayedCardBubble moves={moves} />)
    const bubble = container.querySelector('[data-testid="played-bubble"]')
    expect(bubble.dataset.rows).toBe('2')
    expect(bubble.dataset.cols).toBe('1')
    expect(screen.getAllByTestId('card').length).toBe(4)
  })

  it('一轮 7 张手横向分 3 排、纵向分 3 列', () => {
    const moves = Array.from({ length: 7 }, (_, i) => ({ action: 'PLAY', desc: `P${i}`, cards: [`c${i}`] }))
    const horizontal = render(<PlayedCardBubble moves={moves} />)
    const h = horizontal.container.querySelector('[data-testid="played-bubble"]')
    expect(h.dataset.rows).toBe('3')
    expect(h.dataset.cols).toBe('1')

    const vertical = render(<PlayedCardBubble moves={moves} layout="vertical" />)
    const v = vertical.container.querySelector('[data-testid="played-bubble"]')
    expect(v.dataset.rows).toBe('1')
    expect(v.dataset.cols).toBe('3')
    expect(screen.getAllByTestId('card').length).toBe(14)
  })

  it('出牌文字只显示数字/组合，左/右家文字与牌同向旋转', () => {
    const moves = [{ action: 'PLAY', desc: '一张3', cards: ['H7-0'] }]
    const user = render(<PlayedCardBubble moves={moves} player="User" />)
    expect(screen.getByText('你7')).toBeTruthy()

    const left = render(<PlayedCardBubble moves={moves} player="LeftBot" position="left" />)
    expect(screen.getByText('上家7')).toBeTruthy()
    expect(screen.getByText('上家7').style.transform).toContain('rotate(90deg)')

    const right = render(<PlayedCardBubble moves={moves} player="RightBot" position="right" />)
    expect(screen.getByText('下家7')).toBeTruthy()
    expect(screen.getByText('下家7').style.transform).toContain('rotate(-90deg)')
  })

  it('文字按组合压缩：炸弹/三带二/钢板/顺子', () => {
    const bomb = render(<PlayedCardBubble moves={[{ action: 'PLAY', desc: '出牌', cards: ['H9-0', 'D9-1', 'S9-2', 'C9-3'] }]} player="User" />)
    expect(screen.getByText('你9炸')).toBeTruthy()
    bomb.unmount()

    const triplePair = render(<PlayedCardBubble moves={[{ action: 'PLAY', desc: '出牌', cards: ['H9-0', 'D9-1', 'S9-2', 'H10-0', 'D10-1'] }]} player="User" />)
    expect(screen.getByText('你三9带2 10')).toBeTruthy()
    triplePair.unmount()

    const steel = render(<PlayedCardBubble moves={[{ action: 'PLAY', desc: '出牌', cards: ['H3-0', 'D3-1', 'S3-2', 'H4-0', 'D4-1', 'S4-2'] }]} player="User" />)
    expect(screen.getByText('你333444钢板')).toBeTruthy()
    steel.unmount()

    const straight = render(<PlayedCardBubble moves={[{ action: 'PLAY', desc: '出牌', cards: ['H5-0', 'D6-1', 'S7-2', 'H8-0', 'D9-1'] }]} player="User" />)
    expect(screen.getByText('你5-6-7-8-9')).toBeTruthy()
  })
})

describe('OpponentCards', () => {
  it('牌背张数等于实际剩余（不再封顶10张）', () => {
    const { container } = render(<OpponentCards player="LeftBot" count={27} marks={[]} />)
    // 每行12张，27张 → 12+12+3；牌背 class 为 opp-card-back
    expect(container.querySelectorAll('.opp-card-back').length).toBe(27)
  })

  it('标记牌从牌背中扣除，总数仍等于剩余张数', () => {
    const marks = [
      { id: 'm1', suit: 'H', rank: 3, label: '红桃3', certainty: 'sure' },
      { id: 'm2', suit: 'S', rank: 15, label: '黑桃2', certainty: 'maybe' },
    ]
    const { container } = render(<OpponentCards player="RightBot" count={20} marks={marks} />)
    // 18 张背面 + 2 张已翻开的标记牌 = 20
    expect(container.querySelectorAll('.opp-card-back').length).toBe(18)
    expect(screen.getByText('3')).toBeTruthy()
  })

  it('标记「没有」不占用牌背张数，仍显示红色无标记', () => {
    const marks = [
      { id: 'm1', suit: 'H', rank: 3, label: '红桃3', certainty: 'sure' },
      { id: 'm2', suit: 'S', rank: 15, label: '黑桃2', certainty: 'absent' },
    ]
    const { container } = render(<OpponentCards player="RightBot" count={20} marks={marks} />)
    // 有 1 张确定有从牌背扣除（19 张），没有标记不占牌背位置
    expect(container.querySelectorAll('.opp-card-back').length).toBe(19)
    expect(screen.getByText('无')).toBeTruthy()
  })

  it('已完牌时提示「已完牌」', () => {
    render(<OpponentCards player="PartnerBot" count={0} marks={[]} />)
    expect(screen.getByText('已完牌')).toBeTruthy()
  })
})

describe('ReplayHandStrip', () => {
  it('空手牌显示「已出完」', () => {
    render(<ReplayHandStrip cards={[]} />)
    expect(screen.getByText('已出完')).toBeTruthy()
  })

  it('渲染每个牌的紧凑 Card 牌面', () => {
    render(<ReplayHandStrip cards={['x1', 'x2', 'x3']} variant="top" />)
    expect(screen.getAllByTestId('card').length).toBe(3)
  })

  it('左右家按方向整体旋转，两排变成两列', () => {
    const cards = Array.from({ length: 27 }, (_, i) => `x${i + 1}`)
    const { container } = render(<ReplayHandStrip cards={cards} variant="left" />)
    expect(screen.getAllByTestId('card').length).toBe(27)
    const rotated = container.querySelector('div[style*="rotate(90deg)"]')
    expect(rotated).toBeTruthy()
    // 内层两排：14 + 13
    expect(rotated.firstElementChild.children.length).toBe(2)

    const right = render(<ReplayHandStrip cards={cards} variant="right" />)
    expect(right.container.querySelector('div[style*="rotate(-90deg)"]')).toBeTruthy()
  })

  it('展示玩家标签（对家）', () => {
    render(<ReplayHandStrip cards={['x1']} variant="top" />)
    expect(screen.getByText(/对家/)).toBeTruthy()
  })

  it('vertical 非 compact（无气泡）滚动盒 max-h-[70vh]', () => {
    const { container } = render(<ReplayHandStrip cards={['x1', 'x2', 'x3', 'x4', 'x5']} variant="left" vertical />)
    const scrollBox = container.querySelector('.overflow-y-auto')
    expect(scrollBox).toBeTruthy()
    expect(scrollBox.className).toContain('max-h-[70vh]')
  })

  it('vertical compact（侧家有出牌气泡）滚动盒限高 max-h-[18vh] 且列内牌数更少', () => {
    const { container } = render(<ReplayHandStrip cards={['x1', 'x2', 'x3', 'x4', 'x5', 'x6', 'x7', 'x8', 'x9', 'x10']} variant="left" vertical compact />)
    const scrollBox = container.querySelector('.overflow-y-auto')
    expect(scrollBox.className).toContain('max-h-[18vh]')
    // compact：每列最多 ceil(10/9)=2 张 → 列数 = ceil(10/2) = 5 列
    const cols = scrollBox.querySelectorAll(':scope > div')
    expect(cols.length).toBe(5)
  })
})

describe('ResultModal', () => {
  const baseProps = {
    gameResult: {
      scores: { User: 100, RightBot: -100, PartnerBot: 100, LeftBot: -100 },
      info: { type: '双下', base: 100, mult: 1, capped: false },
      remaining_hands: { LeftBot: ['c1'], RightBot: ['c2', 'c3'] },
    },
    gameResultVisible: true,
    gameId: 'g1',
    lastCompletedGameId: 'g0',
    setGameResultVisible: vi.fn(),
    openReplay: vi.fn(),
    setGameResult: vi.fn(),
    setGameId: vi.fn(),
    setMyHand: vi.fn(),
    resetMoveTracking: vi.fn(),
    closeReplay: vi.fn(),
    setLastCompletedGameId: vi.fn(),
    setStatusMsg: vi.fn(),
    gameOverVoiceTimerRef: { current: null },
    resultShownForGameRef: { current: null },
    setSelected: vi.fn(),
    startNextGame: vi.fn(),
  }

  it('不可见时不渲染', () => {
    const { container } = render(<ResultModal {...baseProps} gameResultVisible={false} />)
    expect(container.querySelector('.game-result-modal')).toBeNull()
  })

  it('可见时渲染标题与结算分数', () => {
    render(<ResultModal {...baseProps} />)
    expect(screen.getByText('🏆 游戏结束')).toBeTruthy()
    expect(screen.getByText('+100')).toBeTruthy() // 我方
    expect(screen.getByText('-100')).toBeTruthy() // 敌方
  })

  it('「继续下一局」点击触发直接开局回调', () => {
    render(<ResultModal {...baseProps} />)
    const btn = screen.getByText('▶ 继续下一局')
    btn.click()
    expect(baseProps.setGameResultVisible).toHaveBeenCalledWith(false)
    expect(baseProps.setMyHand).toHaveBeenCalledWith([])
    expect(baseProps.setSelected).toHaveBeenCalledWith([])
    expect(baseProps.startNextGame).toHaveBeenCalled()
    expect(baseProps.setGameId).not.toHaveBeenCalledWith(null)
  })

  it('「复盘」点击触发 openReplay', () => {
    render(<ResultModal {...baseProps} />)
    const btn = screen.getByText('📹 复盘')
    btn.click()
    expect(baseProps.openReplay).toHaveBeenCalled()
  })

  it('「复盘」点击跳过结算总结语音（cancel TTS + 清 timer）', () => {
    // jsdom 无 speechSynthesis，先补个 stub
    if (!window.speechSynthesis) {
      Object.defineProperty(window, 'speechSynthesis', {
        configurable: true,
        value: { cancel: vi.fn(), speak: vi.fn(), getVoices: vi.fn(() => []) },
      })
    }
    const cancelSpy = vi.spyOn(window.speechSynthesis, 'cancel')
    const timerRef = { current: 12345 }
    render(<ResultModal {...baseProps} gameOverVoiceTimerRef={timerRef} />)
    screen.getByText('📹 复盘').click()
    expect(cancelSpy).toHaveBeenCalled()
    expect(timerRef.current).toBeNull()
    expect(baseProps.openReplay).toHaveBeenCalled()
  })
})
