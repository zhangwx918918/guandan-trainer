// 根据进贡/还贡/抗贡信息，自动给三家手牌加上已知标记。
// 只标“确定有”的牌：进贡牌在收贡方手里，还贡牌在进贡方手里；
// 抗贡时按大王持有人分别标 1 张或 2 张“大王”。

function parseCard(cardId) {
  const s = String(cardId || '');
  const suit = s[0] || 'J';
  let rank = 0;
  try {
    rank = parseInt(s.slice(1).split('-')[0], 10) || 0;
  } catch (_) { /* ignore */ }
  return { suit, rank };
}

export function buildTributeAutoMarks(tribute, gameId, existingMarks = {}) {
  const next = {};
  for (const [p, arr] of Object.entries(existingMarks || {})) next[p] = Array.isArray(arr) ? [...arr] : [];
  const seen = new Set(Object.values(next).flat().map(m => m.id));
  let added = 0;

  const add = (player, cardId, label, key) => {
    if (!player || player === 'User' || !cardId) return;
    const id = `auto_${gameId}_${key}`;
    if (seen.has(id)) return;
    const { suit, rank } = parseCard(cardId);
    const mark = {
      id,
      suit,
      rank,
      label: label || cardId,
      certainty: 'sure',
      auto: true,
    };
    next[player] = [...(next[player] || []), mark];
    seen.add(id);
    added += 1;
  };

  (tribute?.tributes || []).forEach((t, i) => {
    add(t.to, t.card, t.label, `tribute_${i}_${t.card}`);
  });
  (tribute?.returns || []).forEach((r, i) => {
    add(r.to, r.card, r.label, `return_${i}_${r.card}`);
  });
  (tribute?.big_joker_holders || []).forEach((h) => {
    const count = Math.max(0, Number(h.count) || 0);
    for (let i = 0; i < count; i += 1) {
      add(h.player, 'J21-0', '大王', `anti_${h.player}_${i}`);
    }
  });

  return { marks: next, added };
}

// 某家打出牌后，自动移除该家对应点数/花色的标记（大王标记按张移除）。
export function removePlayedMarks(existingMarks = {}, player, cardIds = []) {
  const next = {};
  for (const [p, arr] of Object.entries(existingMarks || {})) next[p] = Array.isArray(arr) ? [...arr] : [];
  if (!player || player === 'User' || !Array.isArray(cardIds) || cardIds.length === 0) {
    return { marks: next, removed: 0 };
  }
  const list = [...(next[player] || [])];
  let removed = 0;
  for (const cid of cardIds) {
    const { suit, rank } = parseCard(cid);
    const idx = list.findIndex(m => m.suit === suit && Number(m.rank) === rank);
    if (idx >= 0) {
      list.splice(idx, 1);
      removed += 1;
    }
  }
  if (removed > 0) next[player] = list;
  return { marks: next, removed };
}
