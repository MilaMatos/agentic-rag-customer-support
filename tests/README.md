# Suíte de Testes (`tests/`)

Esta pasta reúne os **34 testes automatizados** de regressão da pipeline multi-agente, regras HITL, persistência/memória no PostgreSQL, contratos REST/WebSocket e resiliência de modelos LLM.

> **Nota sobre benchmarks estatísticos:** a bateria completa de avaliação de modelos e Skills (`760` execuções em 10 repetições · `931` turnos reais com Juiz Duplo) permanece isolada na branch **`feat/eval-benchmark`**, com os relatórios consolidados disponíveis em `docs/E6/`. Os testes em `tests/` validam a integridade funcional do código de produção na `main`.

---

## 1. Estrutura da Suíte (34 testes)

| Arquivo | Qtd | Marcador | Dependências | Escopo Validado |
| :--- | :---: | :---: | :--- | :--- |
| `test_unit_modulos.py` | 9 | — | Offline | Fatiamento determinístico de chunks, extração de `[[FONTE: ...]]`, prompts dos modos sem chunk (`SEM_COBERTURA_MANUAL`, `FORA_DO_DOMINIO`, `SAUDACAO_OU_VAGO`), auditoria *fail-safe* em JSON inválido, parser de classificação e defaults do `llm_factory.py` (`enable_thinking=False`). |
| `test_hitl_rules.py` | 3 | — | Offline | Cálculo de `was_edited`/`edit_ratio` e garantia de que o Resumidor só é invocado sob demanda no escalonamento N2. |
| `test_db_repo.py` | 5 | — | PostgreSQL | Ciclo de memória por tópico (`chat_sessions`/`chat_messages`/`copilot_traceability`), isolamento por `tenant_id`, encerramento/limpeza de estado quente, fila N2, retry transitório e acionamento/bloqueio de `fallback_llm`. |
| `test_pipeline_db.py` | 2 | — | PostgreSQL | Paralelismo determinístico (barreira) no Turno 1, RAG sem `category_filter`, isolamento de histórico entre tópicos distintos, compactação assíncrona em background e handoff. |
| `test_pipeline_hitl.py` | 2 | — | PostgreSQL | Fluxo multi-turno HITL validando sugestão pendente sem efetivação prematura, continuação de tópico e troca de categoria. |
| `test_api_endpoints.py` | 4 | — | PostgreSQL | Rotas REST (`/health`, `/ready`, `/sessions`, `/close`), isolamento multi-tenant, privacidade `view=client`, WebSockets e fila do especialista. |
| `test_agents.py` | 8 | `llm` | NVIDIA NIM | Testes parametrizados dos 4 agentes com modelos reais (triagem normal/crítica, autoatendimento com manual, *prompt injection*, auditoria N1/alucinação, handoff e compactação de tópico). |
| `test_multiturn.py` | 1 | `llm` | PostgreSQL + NVIDIA NIM | Fluxo E2E multi-turno real validando follow-up, reutilização de cache RAG e escalonamento N2 com geração de `handoff_summary`. |

* **Sem chamadas LLM (`-m "not llm"`):** `25` testes (`12` unitários offline + `13` integração com PostgreSQL/API).
* **Com LLMs reais (`-m "llm"`):** `9` testes (`8` por agente + `1` E2E multi-turno).

---

## 2. Pré-requisitos

1. **Stack Docker ativa** (recomendado — executa dentro do container `api` sem precisar de `venv` local):
   ```bash
   docker compose up -d
   ```
2. **Para testes com marcador `llm` (`test_agents.py`, `test_multiturn.py`):** variável `NVIDIA_API_KEY` configurada no `.env`.

---

## 3. Como Executar

### Via Docker Compose (recomendado)

```bash
# Suíte rápida / CI (25 testes sem chamadas à NVIDIA NIM · ~3.3s)
docker compose exec api pytest -m "not llm" -v -o cache_dir=/tmp/pytest_cache

# Apenas testes unitários puros offline (12 testes)
docker compose exec api pytest tests/test_unit_modulos.py tests/test_hitl_rules.py -v -o cache_dir=/tmp/pytest_cache

# Apenas testes com LLMs reais na NVIDIA NIM (9 testes · ~51s)
docker compose exec api pytest -m "llm" -v -o cache_dir=/tmp/pytest_cache

# Suíte completa (todos os 34 testes)
docker compose exec api pytest -v -o cache_dir=/tmp/pytest_cache

# Executar um arquivo ou caso específico
docker compose exec api pytest tests/test_db_repo.py -v -o cache_dir=/tmp/pytest_cache
docker compose exec api pytest tests/test_db_repo.py -k "fallback" -v -o cache_dir=/tmp/pytest_cache
```

*(Caso prefira rodar fora do container com `venv` local ativado e PostgreSQL acessível em `localhost:5432`, substitua `docker compose exec api pytest ...` por `python -m pytest ...`.)*

---

## 4. Boas Práticas ao Adicionar Novos Testes

* **Separe sempre testes com LLM:** marque qualquer teste que chame a API da NVIDIA NIM com `@pytest.mark.llm` (registrado em `pytest.ini`), mantendo `-m "not llm"` rápido, barato e determinístico para CI.
* **Garanta isolamento e limpeza no PostgreSQL:** utilize identificadores únicos (`uuid4()`) para sessões e chame `repo.limpar_sessao_teste(sid)` e `pipeline.shutdown()` em blocos `finally:`.
* **Mantenha a tabela sincronizada:** ao adicionar novos arquivos ou casos de teste, atualize a tabela da Seção 1 e as contagens de `-m "not llm"` / `-m "llm"`.
