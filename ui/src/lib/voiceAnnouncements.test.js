import { describe, it, expect } from 'vitest'
import { resolveVoicePlan, describeForVoice } from './voiceAnnouncements'

describe('resolveVoicePlan', () => {
  it('过牌用 TTS 说“上家过/对家过/下家过/你过”，不用 MP3', () => {
    const left = resolveVoicePlan('LeftBot', { action: 'PASS', desc: 'PASS', cards: [] })
    expect(left.filename).toBe('pass')
    expect(left.isPass).toBe(true)
    expect(left.useTts).toBe(true)
    expect(left.fullText).toBe('上家过')
    expect(resolveVoicePlan('PartnerBot', { action: 'PASS', desc: 'PASS', cards: [] }).fullText).toBe('对家过')
    expect(resolveVoicePlan('RightBot', { action: 'PASS', desc: 'PASS', cards: [] }).fullText).toBe('下家过')
    expect(resolveVoicePlan('User', { action: 'PASS', desc: 'PASS', cards: [] }).fullText).toBe('你过')
  })

  it('炸弹用 TTS 复述具体牌面（4张A + 赖子）', () => {
    const plan = resolveVoicePlan('PartnerBot', { action: 'PLAY', desc: '4张A (含赖子)', cards: [] })
    expect(plan.filename).toBe('bomb')
    expect(plan.useTts).toBe(true)
    expect(plan.fullText).toBe('对家出牌，四张A 含赖子')
  })

  it('单张继续用逐牌 MP3（single_3），不用 TTS', () => {
    const plan = resolveVoicePlan('RightBot', { action: 'PLAY', desc: '一张3', cards: [] })
    expect(plan.filename).toBe('single_3')
    expect(plan.useTts).toBe(false)
    expect(plan.fullText).toBe('下家出牌，一张三')
  })

  it('顺子/钢板/同花顺/天王炸用 TTS 补全牌面', () => {
    expect(resolveVoicePlan('User', '顺子 3-7').fullText).toBe('顺子 三 到 七')
    expect(resolveVoicePlan('User', '钢板 3-6').useTts).toBe(true)
    expect(resolveVoicePlan('User', '同花顺 3-7').useTts).toBe(true)
    expect(resolveVoicePlan('User', '天王炸').filename).toBe('bomb')
    expect(resolveVoicePlan('User', '天王炸').useTts).toBe(true)
  })

  it('三带二用 TTS 且读成“三张三带对二”', () => {
    const plan = resolveVoicePlan('User', '三3带对2')
    expect(plan.filename).toBe('sandaier_3')
    expect(plan.useTts).toBe(true)
    expect(plan.fullText).toBe('三张三带对二')
  })

  it('describeForVoice 把数字读成中文，括号/横线去掉', () => {
    expect(describeForVoice('4张A (含赖子)')).toBe('四张A 含赖子')
    expect(describeForVoice('顺子 3-7')).toBe('顺子 三 到 七')
    expect(describeForVoice('三3带对2')).toBe('三张三带对二')
  })
})