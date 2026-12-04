from concurrent.futures import ThreadPoolExecutor
from typing import Any

from src.eval.client.client_judge import ClientJudge, DEFAULT_CLIENT_JUDGE
from src.eval.technical.tech_judge import DEFAULT_TECH_JUDGE, TechJudge


class AvaliadorDuplo:
    def __init__(
        self,
        tech_spec: str | dict[str, Any] = DEFAULT_TECH_JUDGE,
        client_spec: str | dict[str, Any] = DEFAULT_CLIENT_JUDGE,
    ):
        self.tech = TechJudge(model_spec=tech_spec)
        self.client = ClientJudge(model_spec=client_spec)
        self.tech_model_name = self.tech.model_name
        self.client_model_name = self.client.model_name

    def avaliar_single(
        self,
        pergunta: str,
        resposta_cliente: str,
        fonte_citada: str,
        conteudo_chunk: str,
        expected_escalation: bool,
        predicted_escalation: bool,
        expected_intent: str = "SUPORTE_VALIDO",
        predicted_intent: str = "SUPORTE_VALIDO",
        modo_turno: str = "MANUAL",
        observacao_cenario: str = "",
        jargao_detectado: bool = False,
    ) -> dict[str, Any]:
        with ThreadPoolExecutor(max_workers=2) as pool:
            fut_tec = pool.submit(
                self.tech.avaliar_single,
                pergunta, resposta_cliente, fonte_citada, conteudo_chunk,
                expected_escalation, predicted_escalation,
                expected_intent, predicted_intent, modo_turno,
                observacao_cenario, jargao_detectado,
            )
            fut_cli = pool.submit(
                self.client.avaliar_single,
                pergunta, resposta_cliente, jargao_detectado,
            )
            return {"tech": fut_tec.result(), "client": fut_cli.result()}

    def avaliar_multiturn(
        self,
        descricao_cenario: str,
        transcricao: str,
        expected_escalation: bool,
        final_escalated: bool,
        handoff_summary: str = "",
        jargao_detectado: bool = False,
        saudacao_repetida: bool = False,
        manuais_usados: str = "",
    ) -> dict[str, Any]:
        with ThreadPoolExecutor(max_workers=2) as pool:
            fut_tec = pool.submit(
                self.tech.avaliar_multiturn,
                descricao_cenario, transcricao, expected_escalation,
                final_escalated, handoff_summary, jargao_detectado,
                saudacao_repetida, manuais_usados,
            )
            fut_cli = pool.submit(
                self.client.avaliar_multiturn,
                transcricao, jargao_detectado, saudacao_repetida,
            )
            return {"tech": fut_tec.result(), "client": fut_cli.result()}