from src.agents.skill_loader import carregar_skill

CLASSIFIER_SYSTEM_PROMPT = carregar_skill("classifier")


def construir_prompt_classificador(
    pergunta_cliente: str,
    historico_recente: str = "",
    categoria_anterior: str = "",
) -> dict[str, str]:
    contexto_memoria = ""
    if historico_recente:
        contexto_memoria = (
            f"\n[HISTÓRICO RECENTE DA SESSÃO (Categoria Anterior: {categoria_anterior})]\n"
            f"{historico_recente}\n"
        )

    user_prompt = f"""Analise a mensagem do cliente considerando sua Skill de triagem e retorne APENAS um JSON válido.
{contexto_memoria}
[MENSAGEM ATUAL DO CLIENTE]:
{pergunta_cliente}

LEMBRETE OPERACIONAL:
- `intent_type`: escolha entre "SUPORTE_VALIDO", "SAUDACAO_OU_VAGO" ou "FORA_DO_DOMINIO".
- Saudação junto com problema real ou resposta curta ao histórico é "SUPORTE_VALIDO".
- Se `is_followup` for true, mantenha a Categoria Anterior ({categoria_anterior or 'N/A'}).
- Para "SAUDACAO_OU_VAGO" ou "FORA_DO_DOMINIO", retorne `search_query` vazio ("")."""

    return {
        "system_prompt": CLASSIFIER_SYSTEM_PROMPT,
        "user_prompt": user_prompt,
    }