from functools import lru_cache
from pathlib import Path

AGENTS_DIR = Path(__file__).resolve().parent


@lru_cache(maxsize=8)
def carregar_skill(agent_dir: str) -> str:
    caminho = AGENTS_DIR / agent_dir / "SKILL.md"
    return caminho.read_text(encoding="utf-8").strip()