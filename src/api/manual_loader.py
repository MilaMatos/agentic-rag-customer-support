import glob
import json
import re
from functools import lru_cache
from pathlib import Path
from typing import Any, Optional

from langchain_text_splitters import MarkdownHeaderTextSplitter

PROJECT_ROOT = Path(__file__).resolve().parents[2]
JSON_DIR = PROJECT_ROOT / "data" / "knowledge_base" / "json"

CHUNK_ID_PATTERN = re.compile(r"^(MAN-[A-Z0-9-]+?)(?:-SEC-(\d+))?$", re.IGNORECASE)


@lru_cache(maxsize=1)
def _carregar_indice_manuais() -> dict[str, dict[str, Any]]:
    """Indexa todos os manuais por doc_id e fatia as seções com a mesma regra do pgvector."""
    indice: dict[str, dict[str, Any]] = {}
    if not JSON_DIR.exists():
        return indice

    splitter = MarkdownHeaderTextSplitter(
        headers_to_split_on=[
            ("#", "categoria_titulo"),
            ("###", "subcategoria"),
        ],
        strip_headers=False,
    )

    for caminho in sorted(glob.glob(str(JSON_DIR / "base_conhecimento_*.json"))):
        with open(caminho, "r", encoding="utf-8") as f:
            documentos = json.load(f)

        if isinstance(documentos, dict):
            documentos = [documentos]

        for doc in documentos:
            doc_id = str(doc.get("doc_id") or "").upper()
            conteudo = doc.get("content") or ""
            metadata = doc.get("metadata") or {}
            if not doc_id or not isinstance(conteudo, str) or not conteudo.strip():
                continue

            texto_limpo = re.sub(r"\n-{3,}\n", "\n\n", conteudo)
            secoes_raw = splitter.split_text(texto_limpo)

            secoes: dict[int, dict[str, str]] = {}
            for idx, secao in enumerate(secoes_raw, start=1):
                texto_secao = secao.page_content.strip()
                if not texto_secao:
                    continue
                secoes[idx] = {
                    "title": secao.metadata.get("subcategoria", "Diretrizes Gerais"),
                    "content": texto_secao,
                }

            indice[doc_id] = {
                "doc_id": doc_id,
                "category": str(metadata.get("category", "Geral")),
                "full_content": conteudo.strip(),
                "sections": secoes,
            }

    return indice


def buscar_manual_por_chunk(chunk_id: str) -> Optional[dict[str, Any]]:
    """Resolve um chunk_id (ex: MAN-BILL-001-SEC-03) ou doc_id (ex: MAN-BILL-001)."""
    match = CHUNK_ID_PATTERN.match((chunk_id or "").strip())
    if not match:
        return None

    doc_id = match.group(1).upper()
    sec_num = int(match.group(2)) if match.group(2) else None

    manual = _carregar_indice_manuais().get(doc_id)
    if not manual:
        return None

    secao = manual["sections"].get(sec_num) if sec_num is not None else None

    return {
        "chunk_id": chunk_id.strip().upper(),
        "doc_id": manual["doc_id"],
        "category": manual["category"],
        "section_number": sec_num if secao else None,
        "section_title": secao["title"] if secao else None,
        "section_content": secao["content"] if secao else None,
        "full_content": manual["full_content"],
    }