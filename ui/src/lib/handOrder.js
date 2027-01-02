// 手牌本地排列（v3.2）：服务器 myHand 仍是出牌权威数据源，
// 这里只做"用户手动整理后的展示顺序"与服务器手牌集合的合并。
// 纯函数，便于单测。

// 合并用户排列与服务器手牌：
// 1) 保留 userOrder 中仍在 serverHand 里的卡（维持相对顺序）；
// 2) 新出现的卡（重发/补牌）按服务器顺序追加到尾部；
// 3) 手牌被整体替换时，filter-then-append 自然退化为服务器顺序（即重置）。
export function reconcileHandOrder(userOrder, serverHand) {
  if (!Array.isArray(serverHand)) return Array.isArray(userOrder) ? userOrder : [];
  if (!Array.isArray(userOrder) || userOrder.length === 0) {
    return serverHand.slice();
  }
  const serverIds = new Set(serverHand);
  const kept = userOrder.filter(id => serverIds.has(id));
  const keptIds = new Set(kept);
  const added = serverHand.filter(id => !keptIds.has(id));
  return [...kept, ...added];
}

// 自动理牌：按牌面从大到小排列（大王、小王、A、K ... 2），同点数集中。
const DESC_ORDER = {
  21: 0, 20: 1, 14: 2, 13: 3, 12: 4, 11: 5, 10: 6,
  9: 7, 8: 8, 7: 9, 6: 10, 5: 11, 4: 12, 3: 13, 15: 14,
}
const SUIT_ORDER = { H: 0, D: 1, S: 2, C: 3, J: 4 }

export function sortHandByRankDesc(hand) {
  if (!Array.isArray(hand)) return []
  const rankOf = (id) => {
    const raw = String(id || '').split('-')[0]
    return parseInt(raw.slice(1), 10) || 0
  }
  const suitOf = (id) => String(id || '')[0]
  return [...hand].sort((a, b) => {
    const ra = rankOf(a), rb = rankOf(b)
    const oa = DESC_ORDER[ra] ?? 99, ob = DESC_ORDER[rb] ?? 99
    if (oa !== ob) return oa - ob
    const sa = SUIT_ORDER[suitOf(a)] ?? 9, sb = SUIT_ORDER[suitOf(b)] ?? 9
    if (sa !== sb) return sa - sb
    return String(a).localeCompare(String(b))
  })
}

// 自动理牌：保留已经理到最左/最右的牌组，只把中间未整理的牌按点数重排。
export function sortHandPreservingEdges(order, serverHand, leftIds = [], rightIds = []) {
  const current = reconcileHandOrder(order, serverHand);
  const leftSet = new Set((leftIds || []).filter(id => current.includes(id)));
  const rightSet = new Set((rightIds || []).filter(id => current.includes(id) && !leftSet.has(id)));
  const left = current.filter(id => leftSet.has(id));
  const right = current.filter(id => rightSet.has(id));
  const middle = sortHandByRankDesc(current.filter(id => !leftSet.has(id) && !rightSet.has(id)));
  return [...left, ...middle, ...right];
}

// 把选中的牌作为一个整体移到最左边或最右边（理牌：同花顺/炸弹放边上）。
// 保留选中牌在原顺序里的相对顺序，其余牌保持相对顺序。
export function moveCardsToEdge(order, serverHand, cardIds, edge = 'left') {
  const current = reconcileHandOrder(order, serverHand);
  const pickedSet = new Set(Array.isArray(cardIds) ? cardIds : []);
  const picked = current.filter(id => pickedSet.has(id));
  if (picked.length === 0) return current;
  const rest = current.filter(id => !pickedSet.has(id));
  return edge === 'right' ? [...rest, ...picked] : [...picked, ...rest];
}

// 对扁平顺序去重并生成稳定唯一 key（React key 用）。
// 服务器同一手牌可能出现重复 id，展示 key 必须唯一。
export function cardsWithKeys(flatOrder) {
  const seen = new Set();
  const out = [];
  for (const id of flatOrder) {
    if (seen.has(id)) continue;
    seen.add(id);
    out.push({ id, key: `${id}-${seen.size - 1}` });
  }
  return out;
}

// 两行布局：row0 = 前 half 张，row1 = 后半。half 与渲染拆分保持一致。
export function computeRowSplit(count) {
  return Math.ceil(count / 2);
}

// (row, slot) → 扁平插入索引；half = computeRowSplit(总卡数)。
export function rowSlotToFlatIndex(row, slot, half) {
  return row === 0 ? slot : half + slot;
}
