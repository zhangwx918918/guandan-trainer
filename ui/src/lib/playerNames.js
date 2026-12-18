// 玩家显示名（3.1 拆分：从 App.jsx 抽出，供 useAudio 等模块共享）
export const PLAYER_DISPLAY_NAMES = {
  User: "你",
  RightBot: "右家",
  PartnerBot: "对家",
  LeftBot: "左家",
};

// 出牌文字用“你/上家/对家/下家”，与声音、桌面方向一致；右家/左家用于分数/头像等旧场景。
export const PLAYER_TEXT_LABELS = {
  User: "你",
  LeftBot: "上家",
  PartnerBot: "对家",
  RightBot: "下家",
};
