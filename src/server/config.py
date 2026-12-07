"""集中读取环境变量。所有密钥只存在服务端环境中，绝不下发到前端。"""
from __future__ import annotations

import os
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def _load_dotenv() -> None:
    p = ROOT / ".env"
    if not p.exists():
        return
    for line in p.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        k, v = line.split("=", 1)
        os.environ.setdefault(k.strip(), v.strip().strip('"').strip("'"))


_load_dotenv()


def env(name: str, default: str = "") -> str:
    return os.environ.get(name, default)


ZHIHU_ACCESS_SECRET = env("ZHIHU_ACCESS_SECRET")
ZHIHU_BASE = env("ZHIHU_BASE", "https://developer.zhihu.com")

# 路由顺序：kanshan(看山工作台) → external(外接模型) → zhida(知乎直答，兜底，受日上限约束)
LLM_BASE_URL = env("LLM_BASE_URL").rstrip("/")
LLM_API_KEY = env("LLM_API_KEY")
LLM_MODEL = env("LLM_MODEL")
LLM2_BASE_URL = env("LLM2_BASE_URL").rstrip("/")
LLM2_API_KEY = env("LLM2_API_KEY")
LLM2_MODEL = env("LLM2_MODEL")
# 第二个外接模型（同一平台时可复用 LLM2 的地址与 Key），用于双模型交叉验证
LLM3_BASE_URL = (env("LLM3_BASE_URL") or env("LLM2_BASE_URL")).rstrip("/")
LLM3_API_KEY = env("LLM3_API_KEY") or env("LLM2_API_KEY")
LLM3_MODEL = env("LLM3_MODEL")
USE_ZHIDA_LLM = env("USE_ZHIDA_LLM", "1") == "1"
ZHIDA_MODEL = env("ZHIDA_MODEL", "zhida-fast-1p5")
ZHIDA_DAILY_CAP = int(env("ZHIDA_DAILY_CAP", "70"))  # 直答总额度 100/天，留出余量给追问功能
ZHIDA_AUDIT_CAP = int(env("ZHIDA_AUDIT_CAP", "40"))  # 「审计直答」每日调用上限（总额度 100/天）
MAX_PIPELINES = int(env("MAX_PIPELINES", "3"))  # 同时运行的体检/审计任务数，其余排队
OAUTH_APP_ID = env("ZHIHU_OAUTH_APP_ID")
OAUTH_APP_KEY = env("ZHIHU_OAUTH_APP_KEY")
OAUTH_REDIRECT_URI = env("ZHIHU_OAUTH_REDIRECT_URI")
OAUTH_MOCK = env("OAUTH_MOCK") == "1"  # 仅本地开发显式开启，公网部署不得开启
OAUTH_ENABLED = OAUTH_MOCK or bool(OAUTH_APP_ID and OAUTH_APP_KEY and OAUTH_REDIRECT_URI)
DEBATE_FULL = env("DEBATE_FULL", "")  # "1" 强制完整三角色辩论；默认仅在非直答模型时启用

# 无凭证时自动进入 Mock，保证本地可演示、可测试
ZHIHU_MOCK = env("ZHIHU_MOCK", "" if ZHIHU_ACCESS_SECRET else "1") == "1"
_HAS_LLM = bool((LLM_BASE_URL and LLM_API_KEY) or (LLM2_BASE_URL and LLM2_API_KEY)
                or (USE_ZHIDA_LLM and ZHIHU_ACCESS_SECRET))
LLM_MOCK = env("LLM_MOCK", "" if _HAS_LLM else "1") == "1"

ENGINE = "r7"  # 写入每份报告；改动取证、分级、裁判逻辑时递增，用来核验报告由哪一版引擎生成

DATA_DIR = Path(env("DATA_DIR", str(ROOT / "data")))
DATA_DIR.mkdir(parents=True, exist_ok=True)
DB_PATH = DATA_DIR / "app.db"
MEDIA_DIR = Path(env("MEDIA_DIR", str(DATA_DIR.parent / "media")))

REPORT_TTL = int(env("REPORT_TTL", str(24 * 3600)))
API_CACHE_TTL = int(env("API_CACHE_TTL", str(6 * 3600)))
RATE_LIMIT_PER_HOUR = int(env("RATE_LIMIT_PER_HOUR", "20"))  # 单 IP；评委可能共用同一个办公网出口
GLOBAL_LIMIT_PER_DAY = int(env("GLOBAL_LIMIT_PER_DAY", "120"))  # 全站每日实时生成上限，保护搜索额度（5000 次/天）
