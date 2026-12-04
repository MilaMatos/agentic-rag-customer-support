from functools import lru_cache
import json
from pathlib import Path
import re
from typing import Any
import yaml
from crewai import Agent, Crew, Process, Task

from src.agents.retry import executar_crew_com_retry


@lru_cache(maxsize=4)
def carregar_skill_eval(caminho_skill: str) -> str:
    conteudo = Path(caminho_skill).read_text(encoding="utf-8")
    if conteudo.startswith("---"):
        partes = conteudo.split("---", 2)
        if len(partes) == 3:
            yaml.safe_load(partes[1])
            return partes[2].strip()
    return conteudo.strip()


def _limpar_think(texto: str) -> str:
    limpo = re.sub(r"<think>.*?</think>", "", texto or "", flags=re.DOTALL)
    limpo = re.sub(r"<think>.*", "", limpo, flags=re.DOTALL)
    return limpo.strip()


def rodar_agente_json(llm, fallback_llm, role: str, backstory: str, prompt: str) -> str:
    agente = Agent(
        role=role,
        goal="Avaliar com rigor técnico e retornar exclusivamente JSON válido.",
        backstory=backstory,
        llm=llm,
        verbose=False,
        allow_delegation=False,
    )
    task = Task(
        description=prompt,
        expected_output="JSON válido com evidencias_falhas, failure_tags, justificativa e notas de 0 a 2.",
        agent=agente,
    )
    crew = Crew(agents=[agente], tasks=[task], process=Process.sequential, verbose=False)
    executar_crew_com_retry(crew, max_tentativas=2, espera_s=2.0, fallback_llm=fallback_llm)
    return task.output.raw or ""


def parsear_avaliacao(raw: str, criterios: tuple[str, ...]) -> dict[str, Any]:
    texto = _limpar_think(raw)
    texto = re.sub(r"^```(?:json)?\s*|\s*```$", "", texto, flags=re.IGNORECASE).strip()
    match = re.search(r"\{.*\}", texto, flags=re.DOTALL)

    dados: dict[str, Any] = {}
    if match:
        try:
            dados = json.loads(match.group(0))
        except json.JSONDecodeError:
            pass

    notas: dict[str, int] = {}
    for c in criterios:
        val = dados.get(c, 0)
        notas[c] = max(0, min(2, int(val))) if isinstance(val, (int, float)) or str(val).isdigit() else 0

    raw_tags = dados.get("failure_tags") or []
    tags = [str(t).strip().upper() for t in raw_tags if str(t).strip()] if isinstance(raw_tags, list) else []

    evidencias = dados.get("evidencias_falhas") or []
    justificativa = str(dados.get("justificativa", "Sem justificativa.")).strip()
    if isinstance(evidencias, list) and evidencias:
        resumo_ev = "; ".join(str(e) for e in evidencias[:3])
        justificativa = f"{justificativa} [Evidências: {resumo_ev}]"

    return {
        "score_total": sum(notas.values()),
        "criteria": notas,
        "failure_tags": sorted(set(tags)),
        "reasoning": justificativa,
    }