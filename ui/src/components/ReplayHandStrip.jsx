// 3.1 拆分：从 App.jsx 抽出的展示组件（复盘手牌条）
// 复盘手牌与打牌界面共用 Card 的牌面（白底、黑/红花色、角标），
// 只在较小 scale 下显示紧凑牌面，避免复盘里出现无背景的简化牌。
import React from 'react'
import Card from './Card'

const ReplayHandStrip = ({ cards = [], variant = "top", vertical = false, compact = false }) => {
  if (!cards || cards.length === 0) {
    return <div className="text-xs text-slate-400">已出完</div>;
  }

  // 根据玩家设置不同的主题背景/边框（牌面本身仍用标准黑/红）
  const getTheme = () => {
    if (variant === "top") return { label: "对家", bg: "bg-blue-900/75", border: "border-blue-700/60" };
    if (variant === "bottom") return { label: "我方", bg: "bg-green-900/75", border: "border-green-700/60" };
    if (variant === "left") return { label: "左家", bg: "bg-orange-900/75", border: "border-orange-700/60" };
    if (variant === "right") return { label: "右家", bg: "bg-red-900/75", border: "border-red-700/60" };
    return { label: "", bg: "bg-slate-900/60", border: "border-slate-600/50" };
  };

  const { label, bg, border } = getTheme();

  // 左右家（上家/下家）：按坐在左右、面向西/东的方向，把手牌整体旋转 90/-90 度；
  // 两排在旋转后变成两列，放在左右侧边，不再横向排列，也不会盖住对家。
  if (!vertical && (variant === "left" || variant === "right")) {
    const perRow = 14;
    const rowCount = Math.ceil(cards.length / perRow);
    const maxRow = Math.min(perRow, cards.length);
    const cardW = 32, cardH = 45, rowGap = 2;
    const innerW = perRow * cardW;
    const innerH = rowCount * cardH + (rowCount - 1) * rowGap;
    const visualW = innerH;
    const visualH = maxRow * cardW;
    const rotation = variant === "left" ? 90 : -90;
    const rows = [];
    for (let i = 0; i < cards.length; i += perRow) rows.push(cards.slice(i, i + perRow));
    return (
      <div className={`flex flex-col items-center gap-1 px-1 py-1 ${bg} border ${border} rounded shadow-sm`}>
        <div className="text-[8px] sm:text-[9px] text-slate-300 font-medium whitespace-nowrap flex-shrink-0">
          {label} · {cards.length}张
        </div>
        <div className="relative flex-shrink-0" style={{ width: visualW, height: visualH }}>
          <div
            className="absolute left-1/2 top-1/2"
            style={{
              width: innerW,
              height: innerH,
              transform: `translate(-50%, -50%) rotate(${rotation}deg)`,
              transformOrigin: 'center',
            }}
          >
            <div className="flex flex-col items-center gap-0.5">
              {rows.map((row, rowIdx) => (
                <div key={rowIdx} className="flex flex-wrap justify-center items-center gap-0 leading-none">
                  {row.map((cid, idx) => (
                    <Card key={`${variant}-${cid}-${idx}`} id={cid} scale={0.4} />
                  ))}
                </div>
              ))}
            </div>
          </div>
        </div>
      </div>
    );
  }

  // 纵向多列（复盘移动端左右家手牌）：每张牌正常大小，利用屏幕高度分列显示。
  // compact：该侧刚出牌（气泡在屏）时，纵向行数更多、行高更矮，整体更短，
  // 配合外层的上移（top-[10%]）让手牌条避开被自己的最新出牌气泡遮挡。
  if (vertical) {
    const cardsPerCol = compact
      ? Math.max(2, Math.ceil(cards.length / 6))
      : Math.max(4, Math.ceil(cards.length / 4));
    const maxH = compact ? 'max-h-[18vh]' : 'max-h-[70vh]';
    const cols = [];
    for (let i = 0; i < cards.length; i += cardsPerCol) {
      cols.push(cards.slice(i, i + cardsPerCol));
    }
    return (
      <div className={`flex flex-row items-start gap-0.5 px-1 py-1 ${bg} border ${border} rounded shadow-sm`}>
        <div className="text-[8px] sm:text-[9px] text-slate-300 font-medium whitespace-nowrap flex-shrink-0">
          {label} · {cards.length}张
        </div>
        <div className={`flex flex-row items-start ${maxH} overflow-y-auto`}>
          {cols.map((col, colIdx) => (
            <div key={colIdx} className="flex flex-col items-center gap-1.5 sm:gap-2">
              {col.map((cid, idx) => (
                <Card key={`${variant}-${cid}-${idx}`} id={cid} scale={0.4} />
              ))}
            </div>
          ))}
        </div>
      </div>
    );
  }

  // 横向（默认）：分组显示，避免过长
  const cardsPerRow = variant === "top" || variant === "bottom" ? 14 : 5;
  const rows = [];
  for (let i = 0; i < cards.length; i += cardsPerRow) {
    rows.push(cards.slice(i, i + cardsPerRow));
  }

  return (
    <div className={`flex flex-col items-center gap-0.5 px-1 py-0.5 sm:py-1 ${bg} border ${border} rounded shadow-sm w-full`}>
      <div className="text-[8px] sm:text-[9px] text-slate-300 font-medium whitespace-nowrap flex-shrink-0">
        {label} · {cards.length}张
      </div>
      {rows.map((row, rowIdx) => (
        <div key={rowIdx} className="flex flex-wrap justify-center items-center gap-0 leading-none flex-shrink-0">
          {row.map((cid, idx) => (
            <Card key={`${variant}-${cid}-${idx}`} id={cid} scale={0.4} />
          ))}
        </div>
      ))}
    </div>
  );
};

export default ReplayHandStrip
