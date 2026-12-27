import json
import os
import re
import httpx
from pathlib import Path
from openai import OpenAI
from dotenv import load_dotenv
from backend.logger import get_logger

log = get_logger(__name__)

load_dotenv()

# ------------------------------------------------------------------
# 运行时模型挑选（本地陪练版，2026-12-09）：
# 前端「模型设置」保存的 role -> model 覆盖，持久化到项目根 model_selection.json。
# 优先级：运行时覆盖 > .env 环境变量。仅覆盖 model 名，key/base_url 不变。
# ------------------------------------------------------------------
_SELECTION_FILE = Path(__file__).resolve().parent.parent / "model_selection.json"
_model_overrides: dict = {}
try:
    if _SELECTION_FILE.exists():
        _model_overrides = json.loads(_SELECTION_FILE.read_text(encoding="utf-8")) or {}
        if not isinstance(_model_overrides, dict):
            _model_overrides = {}
except Exception as _e:  # noqa: BLE001
    log.warning(f"[LLMConfig] 读取 model_selection.json 失败，忽略: {_e}")
    _model_overrides = {}

# 脚本机器人（本地陪练版，2026-12-09）：模型名取此值 → 该角色不接大模型，
# 直接走 backend.ai_client.local_fallback_move（本地贪心策略，秒级出牌）。
# 仅用于三个陪玩 Bot；教练设为此时无推荐（教学面板会提示切回模型）。
SCRIPT_MODEL_ID = "local-script"
SCRIPT_LEVEL_MODELS = {
    "local-script-beginner": "beginner",
    "local-script": "intermediate",
    "local-script-mid": "intermediate",
    "local-script-advanced": "advanced",
}
SCRIPT_LEVEL_LABELS = {
    "beginner": "初级",
    "intermediate": "中级",
    "advanced": "高级",
}

# 可选模型清单（逐个实测可用；延迟为当时实测值）
# provider=nim：NVIDIA NIM（.env 里的 nvapi key）
# provider=qwen：阿里云百炼 Token Plan（sk-sp key + 专属端点，2026-12-09 实测接通）
_NIM_URL = "https://integrate.api.nvidia.com/v1"
_QWEN_URL = "https://token-plan.cn-beijing.maas.aliyuncs.com/compatible-mode/v1"
AVAILABLE_MODELS = [
    {"id": "local-script-beginner", "label": "脚本·初级", "note": "CodexBot strong；本地快算，适合入门", "provider": "local"},
    {"id": SCRIPT_MODEL_ID, "label": "脚本·中级（默认）", "note": "Guandan Master v4 strong；本地强算", "provider": "local"},
    {"id": "local-script-advanced", "label": "脚本·高级", "note": "Polaris max；本地深算，最强但略慢", "provider": "local"},
    {"id": "nvidia/nemotron-3-nano-omni-30b-a3b-reasoning", "label": "Nemotron Nano Omni 30B", "note": "约2-3秒，判断稳（默认陪玩）", "provider": "nim"},
    {"id": "minimaxai/minimax-m3.1-flash", "label": "MiniMax M3.1 Flash", "note": "关思考约3-5秒，理由讲得细（默认教练）", "provider": "nim"},
    {"id": "nvidia/nemotron-3.5-bolt-e4b", "label": "Nemotron Bolt e4b", "note": "约1.5秒，最快；牌风偏激进", "provider": "nim"},
    {"id": "poolside/laguna-xs-2.1", "label": "Laguna XS 2.1", "note": "约1.4秒，快；牌风偏激进", "provider": "nim"},
    {"id": "nvidia/nemotron-3.5-lightning-30b-a3b", "label": "Nemotron Lightning 30B", "note": "思考型，关思考后仍偏慢（10秒+）", "provider": "nim"},
    {"id": "thinkingmachines/inkling-2-small", "label": "Inkling 2 Small", "note": "很慢（30秒+），不建议陪玩", "provider": "nim"},
    {"id": "qwen3.8-flash", "label": "千问 3.8 Flash", "note": "关思考约1秒，判断准（Token Plan 套餐）", "provider": "qwen"},
    {"id": "qwen3.6-flash", "label": "千问 3.6 Flash", "note": "关思考约0.6秒，最快（Token Plan 套餐）", "provider": "qwen"},
    {"id": "qwen4-max-preview", "label": "千问 4 Max Preview", "note": "约3-5秒，旗舰模型（Token Plan 套餐）", "provider": "qwen"},
    {"id": "qwen3.7-plus", "label": "千问 3.7 Plus", "note": "思考型约20秒，偏慢，不建议陪玩", "provider": "qwen"},
    {"id": "Xing4.1-Preview", "label": "电信星辰 Xing4.1 Preview", "note": "关思考约1秒，判断准（天翼AI平台，2026-12-09 实测）", "provider": "teleai"},
]
_MODEL_PROVIDER = {m["id"]: m["provider"] for m in AVAILABLE_MODELS}

# 千问 Token Plan 凭证：从 .env 读 QWEN_LLM_API_KEY（sk-sp 开头，与专属端点配套）
_QWEN_KEY = os.getenv("QWEN_LLM_API_KEY")
# 电信天翼AI开放平台凭证（32位hex key，端点 api-maas.teleai.com.cn，2026-12-09 实测）
_TELEAI_URL = "https://api-maas.teleai.com.cn/v1"
_TELEAI_KEY = os.getenv("TELEAI_LLM_API_KEY")


def thinking_extra_body(role: str) -> dict:
    """关思考参数（2026-12-09 四组合矩阵实测）：
    chat_template_kwargs 在 NIM 与百炼 Token Plan 都有效且真正关思考；
    顶层 enable_thinking 会被 NIM 400 拒绝——故统一只用 chat_template_kwargs。
    非思考型端点返回空 dict。"""
    config = LLMConfigManager.get_config(role)
    base = config.get("base_url") or ""
    if "nvidia.com" in base or "aliyuncs.com" in base or "teleai.com.cn" in base:
        return {"chat_template_kwargs": {"enable_thinking": False}}
    return {}


def get_model_selection() -> dict:
    """当前各角色运行时模型覆盖（不含 key）。"""
    return dict(_model_overrides)


def is_script_bot(role: str) -> bool:
    """该角色是否已切成脚本机器人（本地策略，不调大模型）。"""
    model = LLMConfigManager.get_model_name(role)
    return model in SCRIPT_LEVEL_MODELS or str(model).startswith("local-script-")


def get_script_level(role: str) -> str:
    """脚本机器人难度：beginner / intermediate / advanced。"""
    model = LLMConfigManager.get_model_name(role)
    if model in SCRIPT_LEVEL_MODELS:
        return SCRIPT_LEVEL_MODELS[model]
    if str(model).startswith("local-script-"):
        suffix = str(model)[len("local-script-"):]
        if suffix in SCRIPT_LEVEL_LABELS:
            return suffix
    return "intermediate"


def set_model_selection(selection: dict) -> dict:
    """保存 role -> model 覆盖并持久化。只接受已知角色与清单内模型/自定义非空串。"""
    global _model_overrides
    allowed_roles = {"PartnerBot", "LeftBot", "RightBot", "COACH"}
    clean = {}
    for role, model in (selection or {}).items():
        if role in allowed_roles and isinstance(model, str) and model.strip():
            clean[role] = model.strip()
    _model_overrides = clean
    try:
        _SELECTION_FILE.write_text(json.dumps(clean, ensure_ascii=False, indent=2), encoding="utf-8")
    except Exception as _e:  # noqa: BLE001
        log.warning(f"[LLMConfig] 写 model_selection.json 失败（本次仍生效）: {_e}")
    log.info(f"[LLMConfig] 模型挑选已更新: {clean}")
    return dict(_model_overrides)

# LLM 默认配置：优先 *_LLM_* 新命名；旧 *_GEMINI_* 仍作回退（向后兼容）
# 注意配置名虽叫 GEMINI，实际值可为任意 OpenAI 兼容端点（如 DeepSeek）
_LLM_DEFAULTS = {
    "api_key": os.getenv("LLM_API_KEY", os.getenv("GEMINI_API_KEY")),
    "base_url": os.getenv(
        "LLM_BASE_URL",
        os.getenv("GEMINI_BASE_URL", "https://generativelanguage.googleapis.com/v1beta/openai/"),
    ),
    "model": os.getenv("LLM_MODEL_NAME", os.getenv("GEMINI_MODEL_NAME", "gemini-3-flash-preview")),
    "temperature": float(os.getenv("LLM_TEMPERATURE", os.getenv("GEMINI_TEMPERATURE", "0.1"))),
}


def _bot_env(prefix: str, defaults: dict) -> dict:
    """读取某 Bot 的配置：新前缀 *_LLM_* 优先，旧 *_GEMINI_* 兼容回退。"""
    return {
        "api_key": os.getenv(f"{prefix}_LLM_API_KEY", os.getenv(f"{prefix}_GEMINI_API_KEY")),
        "base_url": os.getenv(f"{prefix}_LLM_BASE_URL", os.getenv(f"{prefix}_GEMINI_BASE_URL", defaults["base_url"])),
        "model": os.getenv(f"{prefix}_LLM_MODEL", os.getenv(f"{prefix}_GEMINI_MODEL", defaults["model"])),
        "temperature": float(os.getenv(f"{prefix}_LLM_TEMPERATURE", os.getenv(f"{prefix}_GEMINI_TEMPERATURE", str(defaults["temperature"])))),
    }


def _coach_env(defaults: dict) -> dict:
    """COACH（复盘教练）配置：新 COACH_LLM_* 优先，旧 COACH_GEMINI_* / COACH_OPENAI_* 兼容回退。"""
    return {
        "api_key": os.getenv("COACH_LLM_API_KEY", os.getenv("COACH_GEMINI_API_KEY", os.getenv("COACH_OPENAI_API_KEY"))),
        "base_url": os.getenv("COACH_LLM_BASE_URL", os.getenv("COACH_GEMINI_BASE_URL", os.getenv("COACH_OPENAI_BASE_URL", os.getenv("OPENAI_BASE_URL", defaults["base_url"])))),
        "model": os.getenv("COACH_LLM_MODEL", os.getenv("COACH_GEMINI_MODEL", os.getenv("COACH_MODEL_NAME", defaults["model"]))),
        "temperature": float(os.getenv("COACH_LLM_TEMPERATURE", os.getenv("COACH_GEMINI_TEMPERATURE", os.getenv("COACH_TEMPERATURE", "0.2")))),
    }


class LLMConfigManager:
    """
    LLM 配置管理器
    负责管理不同 AI 玩家的大模型配置 (API Key, Base URL, Model Name 等)
    """
    
    _clients = {}
    _client_sigs = {}  # role -> (api_key, base_url)：模型设置切换供应商后使缓存失效
    
    # 默认配置 (从环境变量读取)
    DEFAULT_CONFIG = {
        "api_key": os.getenv("OPENAI_API_KEY"),
        "base_url": os.getenv("OPENAI_BASE_URL", "https://api.openai.com/v1"),
        "model": os.getenv("MODEL_NAME", "gpt-5-nano"),
        # "temperature": 0.1,
    }

    # 玩家特定配置：新前缀 *_LLM_* 优先，旧 *_GEMINI_* 作为兼容回退
    # COACH（复盘教练）也走同机制：读 COACH_LLM_*，回退 COACH_GEMINI_* → _LLM_DEFAULTS
    PLAYER_CONFIGS = {
        "PartnerBot": _bot_env("PARTNERBOT", _LLM_DEFAULTS),
        "LeftBot": _bot_env("LEFTBOT", _LLM_DEFAULTS),
        "RightBot": _bot_env("RIGHTBOT", _LLM_DEFAULTS),
        "COACH": _coach_env(_LLM_DEFAULTS),
    }

    @classmethod
    def get_config(cls, role: str) -> dict:
        """获取指定角色的完整配置"""
        config = cls.DEFAULT_CONFIG.copy()
        
        if role in cls.PLAYER_CONFIGS:
            override = cls.PLAYER_CONFIGS[role]
            for k, v in override.items():
                # 允许覆盖为 None (例如显式禁用 temperature)
                config[k] = v
        # 运行时模型挑选优先于 .env（本地陪练版）
        if role in _model_overrides:
            config["model"] = _model_overrides[role]
        # 按所选模型的 provider 配套切换端点与 key（sk-sp 与 nvapi 不可混用）
        provider = _MODEL_PROVIDER.get(config.get("model"))
        if provider == "qwen" and _QWEN_KEY:
            config["base_url"] = _QWEN_URL
            config["api_key"] = _QWEN_KEY
        elif provider == "teleai" and _TELEAI_KEY:
            config["base_url"] = _TELEAI_URL
            config["api_key"] = _TELEAI_KEY
        elif provider == "nim":
            config["base_url"] = _NIM_URL
            config["api_key"] = os.getenv(f"{role.upper()}_LLM_API_KEY") or _LLM_DEFAULTS["api_key"]
        return config

    @classmethod
    def get_client(cls, role: str):
        """
        获取指定角色的 OpenAI Client 实例 (缓存)
        """
        config = cls.get_config(role)
        api_key = config.get("api_key")
        base_url = config.get("base_url")
        sig = (api_key, base_url)
        if role in cls._clients and cls._client_sigs.get(role) != sig:
            cls._clients.pop(role, None)  # 供应商/端点变了，重建 client
        if role not in cls._clients:
            cls._client_sigs[role] = sig
            # 简单的有效性检查
            if api_key:
                try:
                    client = OpenAI(
                        api_key=api_key,
                        base_url=base_url
                    )
                    cls._clients[role] = client
                except Exception as e:
                    log.error(f"[WARN] [LLMConfig] 初始化 {role} 的 Client 失败: {e}")
                    cls._clients[role] = None
            else:
                # print(f"⚠️ [LLMConfig] {role} 未配置 API Key")
                cls._clients[role] = None
                
        return cls._clients.get(role)

    @classmethod
    def get_model_name(cls, role: str) -> str:
        """获取指定角色使用的模型名称"""
        return cls.get_config(role).get("model", "gpt-4o-mini")

    @classmethod
    def get_temperature(cls, role: str) -> float:
        """
        获取指定角色的 Temperature
        如果模型是 o1 系列 (不支持 temperature 参数)，则返回 None
        """
        config = cls.get_config(role)
        model = config.get("model", "").lower()
        
        # o1 系列模型不支持 temperature 参数 (不区分大小写)
        if model.startswith("o3"):
            return None
            
        return config.get("temperature", 0.1)

    @classmethod
    def disable_temperature(cls, role: str):
        """
        运行时禁用指定角色的 temperature 参数
        用于自动修复不支持 temperature 的模型报错
        """
        if role not in cls.PLAYER_CONFIGS:
            cls.PLAYER_CONFIGS[role] = {}
        
        # 显式设置为 None，get_config 会覆盖默认值
        cls.PLAYER_CONFIGS[role]["temperature"] = None
        log.info(f"ℹ️ [LLMConfig] 已为 {role} 永久禁用 temperature 参数")

    # ------------------------------------------------------------------
    # Async 客户端（v2.1 并发改造用）
    # 与上面的同步 client 并存：同步版保留给脚本/测试/降级路径使用，
    # 异步版供 FastAPI async 路由 await 调用，避免阻塞 anyio 线程池。
    # -----------------------------------------------------------------
    _async_clients = {}

    @classmethod
    def get_async_client(cls, role: str):
        """获取指定角色的 AsyncOpenAI 实例（缓存）。"""
        config = cls.get_config(role)
        api_key = config.get("api_key")
        base_url = config.get("base_url")
        sig = (api_key, base_url)
        if role in cls._async_clients and cls._client_sigs.get("async:" + role) != sig:
            cls._async_clients.pop(role, None)
        if role not in cls._async_clients:
            cls._client_sigs["async:" + role] = sig
            if api_key:
                try:
                    from openai import AsyncOpenAI
                    client = AsyncOpenAI(api_key=api_key, base_url=base_url)
                    cls._async_clients[role] = client
                except Exception as e:
                    log.error(f"[WARN] [LLMConfig] 初始化 {role} 的 AsyncClient 失败: {e}")
                    cls._async_clients[role] = None
            else:
                cls._async_clients[role] = None
        return cls._async_clients.get(role)


