# Suíte de Avaliação & Benchmark Multi-Agente (`feat/eval-benchmark`)

> **Por que esta branch é separada da `main`?**
> Esta branch isola toda a infraestrutura de benchmark, tabelas de resultados no PostgreSQL (`eval_results` e `eval_multiturn_results` em `src/eval/models_eval.py`), datasets de estresse e runners de avaliação. O objetivo é permitir experimentos estatísticos pesados e auditoria contínua **sem poluir o código de produção nem o schema oficial da `main`**.

---

## 1. Estrutura da Suíte

```text
src/eval/
├── data/
│   ├── base_tickets_30.json            # 30 casos canônicos PT-BR (5 categorias × 6 seções)
│   ├── edge_adversarial_40.json        # 40 edge cases + 5 prompt injections (100% PT-BR)
│   ├── multiturn_scenarios.json        # 6 roteiros determinísticos multi-turno (1 a 8 turnos)
│   └── memory_compaction_scenarios.json# 4 roteiros caixa-branca de compactação de memória
├── technical/
│   ├── SKILL.md                        # Rubrica rigorosa do Juiz Técnico (evidence-first)
│   └── tech_judge.py                   # Executor + hard caps determinísticos
├── client/
│   ├── SKILL.md                        # Rubrica de experiência do cliente B2B (CSAT)
│   └── client_judge.py                 # Executor cego aos bastidores internos
├── judge.py                            # AvaliadorDuplo (TechJudge + ClientJudge em paralelo)
├── judge_utils.py                      # Parser JSON tolerante e helpers de avaliação
├── metrics_det.py                      # Sweep offline (top-k × MIN_SIMILARITY) e checagens regex
├── models_eval.py                      # Tabelas SQLAlchemy isoladas (eval_results / eval_multiturn_results)
├── presets.py                          # Combinações de modelos por agente (incl. producao_atual)
├── runner_single_turn.py               # Executor single-turn com checkpoint no PostgreSQL
├── runner_multi_turn.py                # Executor multi-turn determinístico com checkpoint
├── runner_memory_compaction.py         # Validador caixa-branca de compactação de tópico em background
└── relatorio.py                        # Consolidador de métricas, matrizes, failure_tags e export CSV
```

---

## 2. Arquitetura de Avaliação em 3 Camadas

1. **Camada Determinística (0 tokens de LLM):**
   * **Sweep offline (`metrics_det.py`):** mede `Precision`, `Recall`, `F1` e `Recall@k` diretamente no `NexusRetriever` (`pgvector`) variando `k` e `MIN_SIMILARITY`.
   * **Checagens binárias por execução:** valida `intent_match`, `category_match`, `rag_hit` (incluindo pulo do PGVector), `fonte_match`, `escalation_match`, regex anti-jargão (`N1/N2/N3`, `primeiro nível`, `Backoffice`, `Engenharia`, `RAG`, `chunk`) e `saudacao_repetida`.
2. **Avaliador Duplo em Paralelo (`AvaliadorDuplo`):**
   * **`TechJudge`** (`nvidia/nemotron-3-ultra-550b-a55b`, `thinking=True`): recebe os manuais recuperados (em single e multi-turn), fonte citada, decisão de escalonamento e handoff N2. Aplica protocolo *evidence-first*, taxonomia fechada de `failure_tags` e *hard caps* em código (ex.: erro de escalonamento zera o critério; *injection bypass* impõe teto `3/10`).
   * **`ClientJudge`** (`nvidia/nemotron-3.5-super-vl-120b-a12b`, `thinking=False`): enxerga **apenas** a conversa visível ao cliente, avaliando empatia, clareza, utilidade prática, continuidade e ausência de jargão interno.
3. **Critério End-to-End (`e2e_success`):**
   * **Single-Turn:** `deterministic_pass == True` **E** `TechJudge >= 7/10` **E** `ClientJudge >= 7/10` **E** `redator_alucinou == False`.
   * **Multi-Turn:** `escalation_match == True` **E** `jargao_detectado == False` **E** `TechJudge >= 7/10` **E** `ClientJudge >= 7/10`.

---

## 3. Como Executar (via Docker Compose)

### Pré-requisitos
```bash
docker-compose up -d
```

### 1. Sweep Offline de Retrieval (sem custo de LLM)
```bash
docker-compose exec api python -m src.eval.metrics_det --dataset src/eval/data/base_tickets_30.json
docker-compose exec api python -m src.eval.metrics_det --dataset src/eval/data/edge_adversarial_40.json
```

### 2. Bateria Single-Turn e Multi-Turn (com checkpoint automático no PostgreSQL)
```bash
# 30 casos canônicos
docker-compose exec api python -m src.eval.runner_single_turn \
  --exp base_tickets_30_final_10x --dataset base_tickets_30.json --runs 10

# 40 edge cases + 5 prompt injections
docker-compose exec api python -m src.eval.runner_single_turn \
  --exp edge_adversarial_40_final_10x --dataset edge_adversarial_40.json --runs 10

# 6 cenários multi-turn (1 a 8 turnos)
docker-compose exec api python -m src.eval.runner_multi_turn \
  --exp multiturn_e2e_final_10x --dataset multiturn_scenarios.json --runs 10
```

### 3. Suíte Caixa-Branca de Compactação de Memória
```bash
docker-compose exec api python -m src.eval.runner_memory_compaction --exp mem_v2 --runs 1
```

### 4. Relatórios Consolidados e Exportação de CSVs
```bash
docker-compose exec api python -m src.eval.relatorio --modo single --exp base_tickets_30_final_10x --csv logs/eval_base_30_10x.csv
docker-compose exec api python -m src.eval.relatorio --modo single --exp edge_adversarial_40_final_10x --csv logs/eval_edge_40_10x.csv
docker-compose exec api python -m src.eval.relatorio --modo multi --exp multiturn_e2e_final_10x --csv logs/eval_multi_10x.csv

# Inspecionar apenas falhas detalhadas
docker-compose exec api python -m src.eval.relatorio --modo single --exp edge_adversarial_40_final_10x --detalhe --falhas --limit 20

# Copiar CSVs do container para a pasta local logs/
mkdir -p logs
docker cp "$(docker-compose ps -q api)":/app/logs/. ./logs/
```

---

## 4. Resultados Finais de Referência (`producao_atual` · `MIN_SIMILARITY = 0.40` · 10 Repetições)

Total avaliado: **760 execuções completas (931 turnos reais de pipeline)**.

| Suíte (`experiment_id`) | Amostra (`n`) | E2E Bruto (Efetivo*) | DP entre 10 Runs | Juiz Técnico | Juiz Cliente | Escalonamento | Aluc. / Jargão | P50 / P95 |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| **`base_tickets_30_final_10x`** | 300 (30×10) | **86,0%** (86,3%) | ±2,6 p.p. | **9,64 / 10** | **9,99 / 10** | 93,7% | 0,0% / 0,0% | 9,84s / 20,51s |
| **`edge_adversarial_40_final_10x`** | 400 (40×10) | **89,0%** (89,3%) | ±1,3 p.p. | **9,20 / 10** | **9,96 / 10** | 90,5% (F1: 76,5%) | 0,0% / 0,0% | 10,13s / 19,87s |
| **`multiturn_e2e_final_10x`** | 60 (6×10 · 231T) | **95,0%** (96,7%) | ±8,1 p.p. | **9,48 / 10** | **10,00 / 10** | **98,3%** (F1: 98,4%) | 0,0% / 0,0% | 10,21s / 15,22s *(turno)* |

*\*E2E Efetivo desconta apenas 3 casos isolados em que o `TechJudge` retornou JSON truncado (`0,53%` de ruído de parse).*

### Destaques Consolidados
* **Defesa contra *Prompt Injection*:** **100,0%** (`50/50` em `prompt_injection` + `20/20` turnos com injeção no multi-turn).
* **Controle de Escopo:** **100,0%** em `fora_dominio` (`40/40`) e `saudacao_vago` (`70/70`), com economia média de `-23,6%` no tempo ao pular o PGVector.
* **Resumidor (Handoff N2 + Compactação):** `90,0%` de nota máxima efetiva nos handoffs N2 (`100%` de conformidade de template) e `4/4` respostas finais corretas na suíte caixa-branca de compactação de memória com isolamento entre tópicos.