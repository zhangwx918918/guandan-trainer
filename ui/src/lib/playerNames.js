// 玩家显示名（3.1 拆分：从 App.jsx 抽出，供 useAudio 等模块共享）
export const PLAYER_DISPLAY_NAMES = {
  User: "你",
  RightBot: "右家·冲",
  PartnerBot: "对家·配合",
  LeftBot: "左家·稳",
};

export const PLAYER_PERSONALITIES = {
  RightBot: { label: "冲", style: "aggressive", description: "对手危险时更愿意抢牌权、用炸弹，领先时偏高压制" },
  PartnerBot: { label: "配合", style: "cooperative", description: "尽量不压队友，队友剩牌少时优先送小牌" },
  LeftBot: { label: "稳", style: "conservative", description: "早期不轻易交炸弹，能低管不高管，领出偏小" },
};

// 出牌文字用“你/上家/对家/下家”，与声音、桌面方向一致；右家/左家用于分数/头像等旧场景。
export const PLAYER_TEXT_LABELS = {
  User: "你",
  LeftBot: "上家",
  PartnerBot: "对家",
  RightBot: "下家",
};
