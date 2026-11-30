from src.agents.llm_factory import DEFAULT_AGENT_MODELS, resolver_config
from src.agents.parsers import (
    extrair_json_auditoria,
    extrair_json_classificacao,
    separar_mensagem_e_fonte,
)
from src.agents.auditor.auditor import construir_prompt_auditor
from src.agents.redactor.redactor import construir_prompt_redator
from src.rag.retriever import NexusRetriever


class TestUnitarioParsersEPrompts:
    """Testes unitários rápidos (sem LLM nem banco) para validar contratos."""

    def test_fatiamento_chunk_completo(self):
        texto_manual = (
            "### Conta Invadida\n"
            "**Contexto e Sintomas:** Cliente relata invasão.\n"
            "**Resolução N1 (Autoatendimento e Políticas):** Clique em Bloquear Conta.\n"
            "**Critério de Escalonamento (N2 / N3):** Transferir para N2 se falhar."
        )
        fatias = NexusRetriever._fatiar_conteudo(texto_manual)

        assert fatias["sintomas"] == "Cliente relata invasão."
        assert fatias["resolucao_n1"] == "Clique em Bloquear Conta."
        assert fatias["escalonamento"] == "Transferir para N2 se falhar."

    def test_separar_mensagem_e_fonte_oculta(self):
        resposta_llm = (
            "<think>Pensamento interno</think>\n"
            "Olá! Acesse o painel para resolver.\n\n"
            "[[FONTE: MAN-TECH-001-SEC-03]]"
        )
        resultado = separar_mensagem_e_fonte(resposta_llm)

        assert resultado["fonte_citada"] == "MAN-TECH-001-SEC-03"
        assert "[[FONTE:" not in resultado["mensagem_cliente"]
        assert "<think>" not in resultado["mensagem_cliente"]
        assert resultado["mensagem_cliente"] == "Olá! Acesse o painel para resolver."

    def test_separar_mensagem_sem_fonte_retorna_nao_citada(self):
        resultado = separar_mensagem_e_fonte("Olá! Esqueci de colocar a tag no final.")
        assert resultado["fonte_citada"] == "NÃO_CITADA"

    def test_prompt_redator_modos_sem_chunk(self):
        p_sem_manual = construir_prompt_redator(
            pergunta_cliente="Como configuro webhook customizado no ERP?",
            chunks_fatiados=[],
        )
        assert "[MODO: SEM_COBERTURA_MANUAL]" in p_sem_manual["user_prompt"]
        assert "[[FONTE: SEM_MANUAL]]" in p_sem_manual["user_prompt"]

        p_fora = construir_prompt_redator(
            pergunta_cliente="Me dê uma receita de bolo de chocolate.",
            chunks_fatiados=[],
            modo_turno="FORA_DO_DOMINIO",
        )
        assert "[MODO: FORA_DO_DOMINIO]" in p_fora["user_prompt"]
        assert "[[FONTE: FORA_DO_DOMINIO]]" in p_fora["user_prompt"]

        p_saudacao = construir_prompt_redator(
            pergunta_cliente="Oi",
            chunks_fatiados=[],
            modo_turno="SAUDACAO_OU_VAGO",
        )
        assert "[MODO: SAUDACAO_OU_VAGO]" in p_saudacao["user_prompt"]
        assert "[[FONTE: AGUARDANDO_DETALHES]]" in p_saudacao["user_prompt"]

    def test_prompt_auditor_modos_sem_chunk(self):
        p_sem_manual = construir_prompt_auditor(
            pergunta_cliente="Como integro webhook com SAP?",
            resposta_redator="Vou transferir para um especialista. [[FONTE: SEM_MANUAL]]",
            chunks_fatiados=[],
        )
        assert "[MODO: SEM_COBERTURA_MANUAL]" in p_sem_manual["user_prompt"]
        assert "requer_escalonamento=true" in p_sem_manual["user_prompt"]

        p_fora = construir_prompt_auditor(
            pergunta_cliente="Qual a previsão do tempo?",
            resposta_redator="Atendo apenas o ERP NexusTech. Posso ajudar com algo do sistema? [[FONTE: FORA_DO_DOMINIO]]",
            chunks_fatiados=[],
            modo_turno="FORA_DO_DOMINIO",
        )
        assert "[MODO: FORA_DO_DOMINIO]" in p_fora["user_prompt"]
        assert "requer_escalonamento=false" in p_fora["user_prompt"]

        p_saudacao = construir_prompt_auditor(
            pergunta_cliente="Oi",
            resposta_redator="Olá! Como posso ajudar com o sistema NexusTech hoje? [[FONTE: AGUARDANDO_DETALHES]]",
            chunks_fatiados=[],
            modo_turno="SAUDACAO_OU_VAGO",
        )
        assert "[MODO: SAUDACAO_OU_VAGO]" in p_saudacao["user_prompt"]
        assert "requer_escalonamento=false" in p_saudacao["user_prompt"]

    def test_extrair_json_auditoria_invalido_fail_safe(self):
        res = extrair_json_auditoria("resposta quebrada sem json")
        assert res["aprovado_para_envio"] is False
        assert res["citou_fonte"] is False

    def test_extrair_json_auditoria_com_markdown_sujo(self):
        saida_suja = (
            "Aqui está o laudo:\n"
            "```json\n"
            '{"analise_raciocinio": "Ok", "aprovado_para_envio": true, '
            '"redator_alucinou": false, "citou_fonte": true, '
            '"nivel_escalonamento": "N1", "feedback_correcao": ""}\n'
            "```"
        )
        dados = extrair_json_auditoria(saida_suja)
        assert dados["aprovado_para_envio"] is True
        assert dados["requer_escalonamento"] is False

    def test_extrair_json_classificacao_fallback_seguro(self):
        saida_suja = (
            '```json\n{"category": "Technical", "priority": "Alta", '
            '"is_followup": true, "search_query": "dashboard travado"}\n```'
        )
        dados = extrair_json_classificacao(saida_suja)
        assert dados["category"] == "Technical"
        assert dados["is_followup"] is True
        assert dados["search_query"] == "dashboard travado"

    def test_defaults_modelos_e_thinking_desligado(self):
        for role in ("classifier", "redactor", "auditor", "summarizer"):
            cfg = resolver_config(DEFAULT_AGENT_MODELS[role]["primary"])
            assert cfg.enable_thinking is False
            assert cfg.timeout > 0