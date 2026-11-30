from src.agents.skill_loader import carregar_skill

SUMMARIZER_SYSTEM_PROMPT = carregar_skill("summarizer")


def construir_prompt_resumo(resposta_final_cliente: str) -> dict[str, str]:
    user_prompt = f"""Leia a transcrição/mensagem do atendimento abaixo:

"{resposta_final_cliente}"

Retorne APENAS as duas linhas do formato de Handoff (sem saudações ou texto extra):
- Ação Tomada: [Resumo de 1 frase do que foi informado ou tentado]
- Próximo Passo: [O que o especialista ou cliente precisa fazer agora]"""

    return {
        "system_prompt": SUMMARIZER_SYSTEM_PROMPT,
        "user_prompt": user_prompt,
    }


def construir_prompt_compactacao_topico(
    categoria: str,
    resumo_anterior: str,
    novas_mensagens: str,
) -> dict[str, str]:
    bloco_anterior = resumo_anterior.strip() if resumo_anterior else "Nenhum resumo anterior."
    user_prompt = f"""Compacte o contexto técnico do tópico '{categoria}' em 1 parágrafo curto (No máximo 10 frases).
Preserve erros, sintomas, passos já tentados (sim/não) e pendências. Ignore saudações.

[RESUMO ANTERIOR]:
{bloco_anterior}

[NOVAS MENSAGENS DO TÓPICO]:
{novas_mensagens}

Retorne APENAS o parágrafo consolidado em Português do Brasil:"""

    return {
        "system_prompt": SUMMARIZER_SYSTEM_PROMPT,
        "user_prompt": user_prompt,
    }