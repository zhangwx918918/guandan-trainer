// 出牌气泡：桌面按轮展示本轮各家打出的全部牌（平铺，不堆叠隐藏），并在每手牌上方写出“谁出哪些牌”。
// 仅依赖 props + <Card>，无 App 状态。左/右家牌竖排，文字随牌顺时针/逆时针旋转，方向一致。
import React from 'react'
import Card from './Card'
import { PLAYER_TEXT_LABELS } from '../lib/playerNames'

const RANK_LABEL = { 11: 'J', 12: 'Q', 13: 'K', 14: 'A', 15: '2', 20: '小王', 21: '大王' };

const cardRank = (cid) => {
  const raw = String(cid).split('-')[0];
  return parseInt(raw.slice(1), 10);
};

const rankLabel = (rank) => RANK_LABEL[rank] || String(rank);

const countsByRank = (cards) => {
  const counts = new Map();
  for (const cid of cards) {
    const rank = cardRank(cid);
    counts.set(rank, (counts.get(rank) || 0) + 1);
  }
  return [...counts.entries()].sort((a, b) => a[0] - b[0]);
};

const isConsecutive = (ranks) => ranks.every((r, i) => i === 0 || r === ranks[i - 1] + 1);

// 只保留数字/组合名，不显示花色，也不一张一张罗列。
export const describeCards = (cards = []) => {
  if (!cards.length) return '';
  const counts = countsByRank(cards);
  const total = cards.length;
  const ranks = counts.map(([r]) => r);

  // 王炸：两张王
  if (total === 2 && counts.length === 1 && (ranks[0] === 20 || ranks[0] === 21) && counts[0][1] === 2) {
    return '王炸';
  }
  // 炸弹：四张同点
  if (total === 4 && counts.length === 1 && counts[0][1] === 4) {
    return `${rankLabel(ranks[0])}炸`;
  }
  // 单张/对子/三张
  if (total === 1) return rankLabel(ranks[0]);
  if (total === 2 && counts.length === 1) return rankLabel(ranks[0]).repeat(2);
  if (total === 3 && counts.length === 1) return rankLabel(ranks[0]).repeat(3);

  // 三带二：三张同点 + 两张同点
  if (total === 5 && counts.length === 2) {
    const [r1, c1] = counts[0];
    const [r2, c2] = counts[1];
    if (c1 === 3 && c2 === 2) return `三${rankLabel(r1)}带2 ${rankLabel(r2)}`;
    if (c1 === 2 && c2 === 3) return `三${rankLabel(r2)}带2 ${rankLabel(r1)}`;
  }

  // 顺子：五张连续单点
  if (total === 5 && counts.length === 5 && counts.every(([, c]) => c === 1) && isConsecutive(ranks)) {
    return ranks.join('-');
  }

  // 钢板：两个连续三张
  if (total === 6 && counts.length === 2 && counts.every(([, c]) => c === 3) && Math.abs(ranks[0] - ranks[1]) === 1) {
    return `${rankLabel(ranks[0]).repeat(3)}${rankLabel(ranks[1]).repeat(3)}钢板`;
  }

  // 飞机：三个连续三张
  if (total === 9 && counts.length === 3 && counts.every(([, c]) => c === 3) && isConsecutive(ranks)) {
    return `${ranks.map((r) => rankLabel(r).repeat(3)).join('')}飞机`;
  }

  // 其余牌型也按点数分组，避免一张一张带花色。
  return counts.map(([r, c]) => rankLabel(r).repeat(c)).join(' ');
};

const PlayedCardBubble = ({ moves = [], layout = "horizontal", position = "bottom", player = "User" }) => {
  const isPassMove = (moveData) => {
    const isString = typeof moveData === 'string';
    const action = isString ? (moveData === "Pass" ? "PASS" : "PLAY") : moveData.action;
    const desc = isString ? moveData : moveData.desc;
    return action === "PASS" || desc === "PASS" || desc === "Pass" || desc === "不出";
  };

  // 本圈显示（父层已按当前圈/每家压缩为最多一条）；保留 PASS 供“谁过”显示。
  const safeMoves = moves || [];
  const displayMoves = safeMoves;

  if (displayMoves.length === 0) return <div className="h-12 w-1"></div>;

  const isVertical = layout === "vertical";
  // 一轮最多 3 排（横向）/ 3 列（纵向）；4–6 张手自动 2 排/2 列，7+ 自动 3 排/3 列。
  const per = displayMoves.length <= 3 ? displayMoves.length : Math.ceil(displayMoves.length / 3);
  const groups = [];
  for (let i = 0; i < displayMoves.length; i += per) groups.push(displayMoves.slice(i, i + per));

  const renderMove = (moveData, key) => {
    const isString = typeof moveData === 'string';
    const desc = isString ? moveData : moveData.desc;
    const cards = isString ? [] : (moveData.cards || []);
    const isPass = isPassMove(moveData);
    const label = PLAYER_TEXT_LABELS[player] || player;
    const rotateClass = position === 'left' ? 'rotate-90' : position === 'right' ? '-rotate-90' : '';

    // 有具体牌 ID：显示牌面（组内牌叠扇，组间平铺），并在每手上方写出“谁出哪些牌”。
    if (cards.length > 0) {
      const text = isPass ? `${label}过` : `${label}${describeCards(cards)}`;
      const rotate = position === 'left' ? 90 : position === 'right' ? -90 : 0;
      const isSide = position === 'left' || position === 'right';
      const gap = isSide ? 'gap-3' : 'gap-2';
      return (
        <div key={key} className={`flex ${isSide ? 'flex-row items-center' : 'flex-col items-center'} ${gap}`}>
          <div className={`relative z-20 shrink-0 ${isSide ? (position === 'left' ? 'order-2' : 'order-1') : ''}`}>
            <div
              className={`max-w-full rounded-md border border-yellow-500/50 bg-slate-900/85 px-1.5 py-0.5 text-center text-[10px] sm:text-xs font-bold leading-tight text-yellow-300 shadow-lg whitespace-nowrap`}
              style={{ transform: `rotate(${rotate}deg)` }}
            >
              {text}
            </div>
          </div>
          <div className={`relative z-0 flex items-center justify-center shrink-0 ${isSide ? (position === 'left' ? 'order-1' : 'order-2') : ''}`}>
            <div className={`flex ${isVertical ? 'flex-col' : 'flex-row'} overflow-visible`}>
              {cards.map((cid, cIdx) => {
                let rotateStyle = {};
                if (position === "left") rotateStyle = { transform: "rotate(90deg)" };
                if (position === "right") rotateStyle = { transform: "rotate(-90deg)" };
                const baseZ = position === "right" ? (50 - cIdx) : cIdx;
                // 左家竖排长牌扇不遮挡操作按钮
                const isVerticalLong = isVertical && position === "left" && cards.length >= 5;
                return (
                  <div
                    key={`${cid}-${cIdx}`}
                    className={`transition-all ${isVertical ? '-mt-8' : '-ml-5'} ${isVerticalLong ? 'pointer-events-none' : ''}`}
                    style={{ ...rotateStyle, zIndex: baseZ }}
                  >
                    <Card
                      id={cid}
                      selected={false}
                      onClick={() => {}}
                      scale={0.7}
                      cornerTextClass="text-sm sm:text-xl"
                      cornerOffsetClass="sm:-translate-y-2"
                      cornerSuitOffsetClass="sm:-mt-2 sm:text-lg"
                      centerOffsetClass="sm:translate-x-2 sm:translate-y-4 sm:text-4xl"
                    />
                  </div>
                );
              })}
            </div>
          </div>
        </div>
      );
    }

    // 降级显示文本（无牌 ID）
    const isBomb = !isPass && desc && (desc.includes("炸") || desc.includes("天王"));
    const colorClass = isPass
      ? "bg-slate-700 text-white border-slate-500"
      : isBomb
        ? "bg-yellow-900/80 text-yellow-300 border-yellow-500 shadow-yellow-500/20"
        : "bg-slate-700 text-white border-slate-500";
    return (
      <div key={key} className={`relative z-20 px-4 py-2 rounded-xl border-2 shadow-lg backdrop-blur-sm ${colorClass} ${rotateClass}`}>
        <span className="font-bold text-sm whitespace-nowrap">{label}{isPass ? '过' : `出${desc || ''}`}</span>
      </div>
    );
  };

  return (
    <div
      data-testid="played-bubble"
      data-direction={isVertical ? "vertical" : "horizontal"}
      data-rows={isVertical ? 1 : groups.length}
      data-cols={isVertical ? groups.length : 1}
      className={`flex ${isVertical ? 'flex-row items-start justify-center' : 'flex-col items-center'} gap-2 sm:gap-3`}
    >
      {groups.map((group, gi) => (
        <div key={gi} className={`flex ${isVertical ? 'flex-col items-center gap-2' : 'flex-row items-center justify-center gap-3'}`}>
          {group.map((moveData, idx) => renderMove(moveData, `${gi}-${idx}`))}
        </div>
      ))}
    </div>
  );
};

export default PlayedCardBubble