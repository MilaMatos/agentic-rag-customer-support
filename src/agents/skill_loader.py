from functools import lru_cache
from pathlib import Path
import re
from typing import Any
import yaml

AGENTS_DIR = Path(__file__).resolve().parent
_FRONTMATTER_RE = re.compile(r"^---\s*\n(.*?)\n---\s*\n?", re.DOTALL)


def _separar_frontmatter(conteudo: str) -> tuple[dict[str, Any], str]:
    match = _FRONTMATTER_RE.match(conteudo)
    if not match:
        return {}, conteudo.strip()

    metadados = yaml.safe_load(match.group(1)) or {}
    corpo = conteudo[match.end():].strip()
    return metadados, corpo


@lru_cache(maxsize=8)
def carregar_skill(agent_dir: str) -> str:
    caminho = AGENTS_DIR / agent_dir / "SKILL.md"
    _, corpo = _separar_frontmatter(caminho.read_text(encoding="utf-8"))
    return corpo


@lru_cache(maxsize=8)
def carregar_metadados_skill(agent_dir: str) -> dict[str, Any]:
    caminho = AGENTS_DIR / agent_dir / "SKILL.md"
    metadados, _ = _separar_frontmatter(caminho.read_text(encoding="utf-8"))
    return metadados