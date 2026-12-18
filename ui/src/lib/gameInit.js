// 3.1 拆分：游戏初始化常量与纯 helper（从 App.jsx 抽出，便于 useGameState 收口时引用）
// 本文件为模块级纯定义：仅依赖 window / import.meta.env，无 React 依赖，可被 App 与 hooks 共享。

export const SOUND_BASE = (import.meta.env.BASE_URL || "/").replace(/\/+$/, "/");
export const PLAY_SFX = `${SOUND_BASE}sounds/common/play_card.wav`; // 短促出牌音效，紧接语音播报
export const BOMB_SFX = `${SOUND_BASE}sounds/common/bomb.mp3`; // 炸弹爆炸音效
export const WIN_SFX = `${SOUND_BASE}sounds/sfx/sfx_cheer.mp3`; // [新增] 胜利欢呼音效
export const GAME_OVER_SFX = `${SOUND_BASE}sounds/sfx/sfx_gameover.mp3`;
export const ERROR_SFX = `${SOUND_BASE}sounds/sfx/sfx_error_short.mp3`; // 错误短音效
export const ERROR_VOICE_BASE = `${SOUND_BASE}sounds/voice/error/`;
export const SHOW_RESULT_AFTER_FLUSH_MS = 600; // 小屏/移动端需要更长时间完成渲染
export const MIN_RESULT_AFTER_LAST_RENDER_MS = 1200; // 至少让最后一手在桌面上可见一会儿再弹结算
export const FINISH_SETTLE_MS = 2500; // 进入 finished 后至少等待一段时间，给移动端 1-2 次轮询窗口补齐最后几手

// 使用 import.meta.glob 获取所有获胜音效
// 注意：需要确保目录 `sounds/sfx/` 下有对应文件：
// win_User.mp3, win_LeftBot.mp3, win_RightBot.mp3, win_PartnerBot.mp3
// 以及 announce_touyou.mp3, announce_eryou.mp3, announce_sanyou.mp3, announce_score.mp3
// (如果部分缺失，loadAudio 会 fail gracefully)

export const createEmptyRoundMoves = () => ({
  User: [],
  RightBot: [],
  PartnerBot: [],
  LeftBot: []
});

export const PLAYER_LABELS = {
  User: "我方 (User)",
  RightBot: "右家 (RightBot)",
  PartnerBot: "对家 (PartnerBot)",
  LeftBot: "左家 (LeftBot)"
};

export const DEFAULT_TOTAL_SCORES = { User: 0, RightBot: 0, PartnerBot: 0, LeftBot: 0 };
export const ANON_ID_KEY = "game:anon_id";
export const LOCAL_SCORE_KEY = "game:local_total_scores";

export const getAnonId = () => {
  try {
    let id = window.localStorage.getItem(ANON_ID_KEY);
    if (!id) {
      if (window.crypto && typeof window.crypto.randomUUID === 'function') {
        id = window.crypto.randomUUID();
      } else {
        id = `anon_${Date.now()}_${Math.random().toString(36).slice(2, 10)}`;
      }
      window.localStorage.setItem(ANON_ID_KEY, id);
    }
    return id;
  } catch (_) {
    return `anon_${Date.now()}_${Math.random().toString(36).slice(2, 10)}`;
  }
};

export const loadLocalScores = () => {
  try {
    const raw = window.localStorage.getItem(LOCAL_SCORE_KEY);
    if (!raw) return { ...DEFAULT_TOTAL_SCORES };
    const parsed = JSON.parse(raw);
    return {
      User: Number(parsed?.User || 0),
      RightBot: Number(parsed?.RightBot || 0),
      PartnerBot: Number(parsed?.PartnerBot || 0),
      LeftBot: Number(parsed?.LeftBot || 0)
    };
  } catch (_) {
    return { ...DEFAULT_TOTAL_SCORES };
  }
};

export const saveLocalScores = (scores) => {
  try {
    const payload = {
      User: Number(scores?.User || 0),
      RightBot: Number(scores?.RightBot || 0),
      PartnerBot: Number(scores?.PartnerBot || 0),
      LeftBot: Number(scores?.LeftBot || 0)
    };
    window.localStorage.setItem(LOCAL_SCORE_KEY, JSON.stringify(payload));
  } catch (_) {
    // ignore
  }
};

export const mergeScores = (base, delta) => ({
  User: Number(base?.User || 0) + Number(delta?.User || 0),
  RightBot: Number(base?.RightBot || 0) + Number(delta?.RightBot || 0),
  PartnerBot: Number(base?.PartnerBot || 0) + Number(delta?.PartnerBot || 0),
  LeftBot: Number(base?.LeftBot || 0) + Number(delta?.LeftBot || 0)
});

// 复盘轮转优化：给定当前 history 下标，计算「下一次应停靠」的下标。
// 玩法是每手依次展示，但轮次结束时（某家出牌 + 其余三家 PASS + ROUND_END）会重复展示
// 赢家刚出过的牌，显得拖沓。这里把轮末尾巴折叠掉：
//   - 一串 PASS 若以 ROUND_END 收尾（= 前一 PLAY 是轮末赢家手）→ 整段折叠到下一轮首发；
//   - 中途的 PASS（后面还有人出牌）照常展示；
//   - ROUND_END 是纯轮次标记，直接跳过。
// 返回的 index 恒为合法下标（0..len-1），供 advanceReplay / 进度跳转复用。
export const replaySkipTarget = (history, index) => {
  const len = Array.isArray(history) ? history.length : 0;
  if (len === 0) return -1;
  const clamp = (i) => Math.max(0, Math.min(i, len - 1));
  let i = clamp(index);
  const m = history[i];
  if (!m) return i;

  if (m.action === "ROUND_END") {
    i += 1;
    while (i < len && history[i] && (history[i].action === "ROUND_END" || history[i].action === "PASS")) i++;
    return i >= len ? len - 1 : i;
  }

  if (m.action === "PASS") {
    // 这串 PASS 是否以 ROUND_END 收尾（轮末尾巴）？
    let j = i;
    while (j < len && history[j] && history[j].action === "PASS") j++;
    if (j < len && history[j] && history[j].action === "ROUND_END") {
      let k = j + 1;
      while (k < len && history[k] && (history[k].action === "ROUND_END" || history[k].action === "PASS")) k++;
      return k >= len ? len - 1 : k;
    }
    return i; // 中途 PASS，照常展示
  }

  return i; // PLAY
};

// 复盘「上一轮」跳转：在 history 中找 index 之前最近一个 PLAY 下标。
// 返回下标或 -1（已到开头）。供进度条「上一轮」按钮使用。
export const replayPrevTarget = (history, index) => {
  const len = Array.isArray(history) ? history.length : 0;
  if (len === 0) return -1;
  for (let i = index - 1; i >= 0; i--) {
    const m = history[i];
    if (m && m.action === "PLAY") return i;
  }
  return -1;
};

// 复盘桌面：按「轮」收牌。遇到 ROUND_END 就清空四家本轮的牌，
// 翻到下一轮时桌面是空的，不会把前几轮的牌一直堆着。
export const buildReplayRoundMoves = (history) => {
  const mapped = createEmptyRoundMoves();
  if (!Array.isArray(history)) return mapped;
  for (const move of history) {
    if (!move) continue;
    if (move.action === "ROUND_END") {
      for (const key of Object.keys(mapped)) mapped[key] = [];
      continue;
    }
    if (move.action === "PASS" || !move.player) continue;
    if (!mapped[move.player]) mapped[move.player] = [];
    mapped[move.player].push({
      action: move.action,
      desc: move.desc || (move.action === "PASS" ? "PASS" : move.action),
      cards: Array.isArray(move.cards) ? [...move.cards] : [],
    });
  }
  return mapped;
};

// 当前圈：roundMoves 按「局」累积，UI 只需要「当圈」的牌/文字。
// 一圈以「某家 PLAY + 其余三家 PASS」结束；下一圈从之后的下一 PLAY 开始。
// 若当前圈刚结束、还没有下一 PLAY，则保留刚结束的那张 PLAY（赢家手），
// 等下一圈首发到来后自动切换；ROUND_END 整局结束，清空并从下一局之后开始。
export const buildCircleMoves = (history) => {
  const mapped = createEmptyRoundMoves();
  if (!Array.isArray(history)) return mapped;

  let start = 0;
  for (let i = 0; i < history.length; i++) {
    const m = history[i];
    if (!m) continue;
    if (m.action === "ROUND_END") {
      start = i + 1;
      continue;
    }
    if (m.action !== "PLAY") continue;

    const circleEnd = [1, 2, 3].every(k => history[i + k]?.action === "PASS");
    if (!circleEnd) continue;

    // 找圈结束之后的下一 PLAY（中间若遇 ROUND_END 说明这局已经收盘，不作为新圈）。
    let j = i + 4;
    let nextPlay = -1;
    while (j < history.length && history[j]?.action !== "ROUND_END") {
      if (history[j]?.action === "PLAY") {
        nextPlay = j;
        break;
      }
      j++;
    }
    start = nextPlay >= 0 ? nextPlay : i;
  }

  for (let k = start; k < history.length; k++) {
    const m = history[k];
    if (!m) continue;
    if (m.action === "ROUND_END") break;
    if (m.action !== "PLAY" || !m.player) continue;
    if (!mapped[m.player]) mapped[m.player] = [];
    mapped[m.player].push({
      action: m.action,
      desc: m.desc || (m.action === "PASS" ? "PASS" : m.action),
      cards: Array.isArray(m.cards) ? [...m.cards] : [],
    });
  }
  return mapped;
};

// 当前圈显示：保留本圈内每家的所有出牌（不再只留最新一手）；
// PASS 只在该家本圈最后动作是 PASS 时追加一条“过”，不吞掉之前打出的牌。
// 三家 PASS 后本圈结束并收牌；下一圈从下一家 PLAY 重新开始。
export const buildCircleDisplay = (history) => {
  const mapped = createEmptyRoundMoves();
  if (!Array.isArray(history)) return mapped;

  // 找当前圈的起点：最后一个「PLAY + 三家 PASS」之后的下一个 PLAY。
  // 若三家 PASS 后还没有下一手 PLAY，则桌面已收牌（start = history.length）。
  let start = 0;
  for (let i = 0; i < history.length; i++) {
    const m = history[i];
    if (!m) continue;
    if (m.action === "ROUND_END") {
      start = i + 1;
      continue;
    }
    if (m.action !== "PLAY") continue;
    const circleEnd = [1, 2, 3].every(k => history[i + k]?.action === "PASS");
    if (!circleEnd) continue;

    let j = i + 4;
    let nextPlay = -1;
    while (j < history.length && history[j]?.action !== "ROUND_END") {
      if (history[j]?.action === "PLAY") {
        nextPlay = j;
        break;
      }
      j++;
    }
    start = nextPlay >= 0 ? nextPlay : history.length;
  }

  const state = {};
  for (let k = start; k < history.length; k++) {
    const m = history[k];
    if (!m) continue;
    if (m.action === "ROUND_END") break;
    if (!m.player) continue;
    if (!state[m.player]) state[m.player] = { plays: [], lastAction: null, lastPass: null };
    if (m.action === "PLAY") {
      state[m.player].plays.push(m);
      state[m.player].lastAction = "PLAY";
      state[m.player].lastPass = null;
    } else if (m.action === "PASS") {
      state[m.player].lastAction = "PASS";
      state[m.player].lastPass = m;
    }
  }

  for (const p of Object.keys(mapped)) {
    const s = state[p];
    if (!s) continue;
    for (const play of s.plays) {
      mapped[p].push({
        action: "PLAY",
        desc: play.desc || "出牌",
        cards: Array.isArray(play.cards) ? [...play.cards] : [],
        ts: play.ts ?? 0,
      });
    }
    if (s.lastAction === "PASS") {
      mapped[p].push({
        action: "PASS",
        desc: "PASS",
        cards: [],
        ts: s.lastPass?.ts ?? 0,
      });
    }
  }
  return mapped;
};

// 复盘跳转：精确/跳轮/上一轮都只改下标，是否播放保持用户当前选择。
// 旧实现每次跳转都强制 setReplayPlaying(true)，导致暂停后点「下一张」会自动恢复播放、
// 暂停按钮失效。这里把 playing 原样返回，由调用方设置。
export const applyReplayScrub = ({ history, index, mode = "exact", currentIndex = -1, isPlaying = false }) => {
  const list = Array.isArray(history) ? history : [];
  const max = list.length - 1;
  if (max < 0) return { index: -1, playing: isPlaying };
  let target = index;
  if (mode === "skip") target = replaySkipTarget(list, index);
  else if (mode === "prev") target = replayPrevTarget(list, currentIndex < 0 ? 0 : currentIndex);
  if (target < 0) return { index: currentIndex, playing: isPlaying };
  target = Math.max(0, Math.min(target, max));
  return { index: target, playing: isPlaying };
};
