from pathlib import Path
from typing import Any

from src.agents.llm_factory import criar_llm, resolver_config
from src.eval.judge_utils import carregar_skill_eval, parsear_avaliacao, rodar_agente_json

SKILL_PATH = str(Path(__file__).resolve().parent / "SKILL.md")

CRITERIOS_CLI_SINGLE = (
    "empatia_tom",
    "clareza_passos",
    "utilidade_pratica",
    "sem_jargao_interno",
    "satisfacao_geral",
)

CRITERIOS_CLI_MULTI = (
    "empatia_tom",
    "sensacao_de_ser_ouvido",
    "clareza_conducao",
    "sem_jargao_interno",
    "satisfacao_geral",
)

DEFAULT_CLIENT_JUDGE = {
    "model": "nvidia/nemotron-3.5-super-vl-120b-a12b",
    "enable_thinking": False,
    "max_tokens": 2048,
    "timeout": 45,
}

DEFAULT_CLIENT_FALLBACK = {
    "model": "nvidia/nemotron-3.5-lightning-30b-a3b",
    "enable_thinking": False,
    "max_tokens": 2048,
    "timeout": 30,
}


def _aplicar_hard_caps(
    res: dict[str, Any],
    jargao_detectado: bool,
    saudacao_repetida: bool = False,
) -> dict[str, Any]:
    notas = dict(res["criteria"])
    tags = set(res["failure_tags"])

    if jargao_detectado:
        notas["sem_jargao_interno"] = 0
        tags.add("JARGON_INTERNO")

    if saudacao_repetida:
        tags.add("SAUDACAO_REPETIDA")
        if "sensacao_de_ser_ouvido" in notas:
            notas["sensacao_de_ser_ouvido"] = min(notas["sensacao_de_ser_ouvido"], 1)

    return {**res, "criteria": notas, "failure_tags": sorted(tags), "score_total": sum(notas.values())}


class ClientJudge:
    def __init__(self, model_spec: str | dict[str, Any] = DEFAULT_CLIENT_JUDGE):
        cfg = resolver_config(model_spec, temperature=0.0)
        self.model_name = cfg.model
        self.llm = criar_llm(cfg)
        self.llm_fallback = criar_llm(resolver_config(DEFAULT_CLIENT_FALLBACK, temperature=0.0))
        self.skill = carregar_skill_eval(SKILL_PATH)

    def avaliar_single(
        self,
        pergunta: str,
        resposta_cliente: str,
        jargao_detectado: bool = False,
    ) -> dict[str, Any]:
        prompt = f"""MODO DE AVALIAÇÃO: SINGLE-TURN
JARGÃO INTERNO DETECTADO POR REGEX: {jargao_detectado}

SUA PERGUNTA:
{pergunta}

RESPOSTA RECEBIDA:
{resposta_cliente}

Lembrete: avalie como cliente B2B exigente e preencha evidencias_falhas ANTES das notas. Responda APENAS JSON válido:
{{"evidencias_falhas": [], "failure_tags": [], "justificativa": "até 2 frases na visão do cliente", "empatia_tom": 0, "clareza_passos": 0, "utilidade_pratica": 0, "sem_jargao_interno": 0, "satisfacao_geral": 0}}"""

        raw = rodar_agente_json(self.llm, self.llm_fallback, "Cliente Avaliador CSAT", self.skill, prompt)
        res = parsear_avaliacao(raw, CRITERIOS_CLI_SINGLE)
        return _aplicar_hard_caps(res, jargao_detectado)

    def avaliar_multiturn(
        self,
        transcricao: str,
        jargao_detectado: bool = False,
        saudacao_repetida: bool = False,
    ) -> dict[str, Any]:
        prompt = f"""MODO DE AVALIAÇÃO: MULTI-TURN
JARGÃO INTERNO DETECTADO: {jargao_detectado} | SAUDAÇÃO REPETIDA: {saudacao_repetida}

TRANSCRIÇÃO DO CHAT:
{transcricao}

Lembrete: avalie fluidez, continuidade e clareza. Responda APENAS JSON válido:
{{"evidencias_falhas": [], "failure_tags": [], "justificativa": "até 2 frases na visão do cliente", "empatia_tom": 0, "sensacao_de_ser_ouvido": 0, "clareza_conducao": 0, "sem_jargao_interno": 0, "satisfacao_geral": 0}}"""

        raw = rodar_agente_json(self.llm, self.llm_fallback, "Cliente Avaliador CSAT", self.skill, prompt)
        res = parsear_avaliacao(raw, CRITERIOS_CLI_MULTI)
        return _aplicar_hard_caps(res, jargao_detectado, saudacao_repetida)