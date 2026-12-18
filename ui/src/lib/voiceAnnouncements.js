// 出牌播报方案：具体牌型用已有逐牌 MP3（single_/pair_/triple_/sandaier_），
// 无法体现具体牌面的组合（炸弹、顺子、钢板、同花顺、连对、炸天王、兜底）用
// 浏览器 TTS 复述 desc，保证听到“四张A”“顺子 三到七”等，不是只听“炸弹”。
export const PLAYER_IDENTITY = {
  RightBot: '下家',
  PartnerBot: '对家',
  LeftBot: '上家',
};

// 这些文件名只说明牌型，不含具体牌面，需要 TTS 补全。
const GENERIC_VOICE_FILES = new Set([
  'bomb',
  'flush',
  'plate',
  'straight',
  'pairs_straight',
  'rocket',
  'triple_pair',
  'play',
]);

const DIGIT_CHINESE = ['零', '一', '二', '三', '四', '五', '六', '七', '八', '九'];

export function describeForVoice(desc) {
  if (!desc) return '';
  let text = String(desc)
    .replace(/[♣♠♦♥]/g, '')
    .replace(/三(\d)带对(\d)/g, '三张$1带对$2')
    .replace(/10/g, '十')
    .replace(/\d/g, (d) => DIGIT_CHINESE[Number(d)] || d)
    .replace(/\s*\(\s*含赖子\s*\)/g, ' 含赖子')
    .replace(/\s*-\s*/g, ' 到 ')
    .replace(/\s+/g, ' ')
    .trim();
  return text;
}

export function resolveVoicePlan(player, moveOrDesc) {
  let desc = '';
  let action = '';
  if (typeof moveOrDesc === 'string') {
    desc = moveOrDesc;
  } else if (moveOrDesc) {
    desc = moveOrDesc.desc || '';
    action = moveOrDesc.action || '';
  }

  const cleaned = desc.replace(/[♣♠♦♥]/g, '');
  let filename = 'play';

  if (action === 'PASS' || cleaned.toUpperCase().includes('PASS') || cleaned.includes('不出')) {
    filename = 'pass';
  } else if (cleaned.startsWith('一张')) {
    const rank = cleaned.replace('一张', '').trim().toUpperCase();
    filename = `single_${rank}`;
  } else if (cleaned.startsWith('对')) {
    const rank = cleaned.replace('对', '').trim().toUpperCase();
    filename = `pair_${rank}`;
  } else if (cleaned.startsWith('三张')) {
    const rank = cleaned.replace('三张', '').trim().toUpperCase();
    filename = `triple_${rank}`;
  } else if (cleaned.includes('带对') || (cleaned.includes('三') && cleaned.includes('带'))) {
    const match = cleaned.match(/三(?:张)?([0-9JQKA2jqka2小大]+)/i);
    if (match) {
      filename = `sandaier_${match[1].toUpperCase()}`;
    } else {
      filename = 'triple_pair';
    }
  } else if (cleaned.includes('顺子')) {
    filename = 'straight';
  } else if (cleaned.includes('连对')) {
    filename = 'pairs_straight';
  } else if (cleaned.includes('钢板')) {
    filename = 'plate';
  } else if (cleaned.includes('炸弹') || /\d+张/.test(cleaned)) {
    filename = 'bomb';
  } else if (cleaned.includes('同花顺')) {
    filename = 'flush';
  } else if (cleaned.includes('天王炸') || cleaned.includes('四大天王') || cleaned.includes('天王')) {
    filename = 'bomb';
  } else {
    filename = 'play';
  }

  const isPass = filename === 'pass';
  const useTts = isPass
    || GENERIC_VOICE_FILES.has(filename)
    || filename.startsWith('sandaier');
  const identity = PLAYER_IDENTITY[player] || '';
  const spokenDesc = describeForVoice(desc);

  let fullText;
  if (isPass) {
    fullText = identity ? `${identity}过` : '你过';
  } else if (identity) {
    fullText = `${identity}出牌，${spokenDesc}`;
  } else {
    fullText = spokenDesc;
  }

  return { filename, isPass, useTts, fullText, desc };
}