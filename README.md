# NexusTech Support Copilot

Assistente inteligente (copiloto) de suporte técnico B2B construído com arquitetura multi-agente, consulta controlada a manuais oficiais, operação **Human-in-the-Loop (N1 → N2/N3)** e interface web em tempo real via WebSockets.

> **Portal de Documentação Interativa:** acesse a documentação completa (Visão Geral, Guia de Uso com telas reais, Arquitetura, Agentes) em **[milamatos.github.io/agentic-rag-customer-support](https://milamatos.github.io/agentic-rag-customer-support/)**.

## Sobre o Projeto

Em operações de suporte corporativo, atendentes de primeiro nível (N1) precisam consultar manuais extensos sob pressão, manter consistência nas respostas e identificar rapidamente quando um chamado envolve risco (como fraude ou falta de procedimento documentado) e precisa de um especialista.

O **NexusTech Support Copilot** resolve esse gargalo atuando ao lado do atendente — **nunca respondendo ao cliente sem supervisão humana**:

1. **O cliente envia sua dúvida** em um chat web limpo (inclusive em várias mensagens seguidas, agrupadas automaticamente antes da análise).
2. **A pipeline de IA analisa o pedido**, busca o trecho exato do manual oficial da empresa, redige uma sugestão de resposta natural em português e executa uma auditoria interna contra alucinações, jargões internos e gatilhos de escalonamento.
3. **O atendente N1 mantém o controle total**, revisando o rascunho sugerido, consultando o manual clicável na própria tela e decidindo entre aprovar, editar, responder manualmente ou escalar o chamado.
4. **O especialista N2/N3 assume, quando necessário**, recebendo um resumo executivo de 2 linhas gerado automaticamente com o histórico relevante e o próximo passo, enquanto o atendente N1 deixa de intervir na sessão.

### Destaques Validados

* **Controle e segurança:** `100%` de bloqueio contra *prompt injection* (`50/50` single-turn e `20/20` turnos adversariais multi-turn), `0%` de alucinação flagrada pelo Auditor QA e `0%` de vazamento de jargão interno.
* **Desempenho em escala (bateria final de 10 repetições):** `760` execuções (`931` turnos de pipeline) com **`88,3%` E2E global** (`88,7%` efetivo), **`95,0%` E2E em conversas multi-turno** (`96,7%` efetivo) e nota média **`9,97 / 10`** no Juiz Cliente (`10,00` no multi-turno).
* **Qualidade de engenharia:** **34 testes automatizados** (`25` rápidos offline/DB + `9` com LLMs reais), failover automático entre modelos na NVIDIA NIM e stack 100% containerizada com Docker Compose.

---

## Pré-requisitos

* Docker e Docker Compose
* Chave de API válida da [NVIDIA NIM](https://build.nvidia.com/) (`NVIDIA_API_KEY`)

---

## Quickstart via Docker

### 1. Configuração Inicial

Crie o arquivo `.env` na raiz a partir do modelo e preencha `NVIDIA_API_KEY` com sua chave gerada:

```bash
cp .env.example .env
```

### 2. Subir a Stack Completa (PostgreSQL + pgvector, API e Front-end)

```bash
docker compose up -d --build
```

*(Se estiver usando Compose v1, utilize `docker-compose` no lugar de `docker compose`.)*

### 3. Inicializar Tabelas e Ingerir os Manuais (primeira execução)

```bash
docker compose exec api python -c "from src.db.connection import criar_tabelas; criar_tabelas()"
docker compose exec api python -m src.ingestion.vector_pipeline
```

### 4. Acessar a Aplicação

Abra as três visões lado a lado no navegador para acompanhar o fluxo completo em tempo real:

* **Cliente:** http://localhost:5173/?role=client
* **Atendente N1:** http://localhost:5173/?role=agent
* **Especialista N2/N3:** http://localhost:5173/?role=specialist
* **API (Swagger / OpenAPI):** http://localhost:8000/docs
* **Health / Readiness Check:** http://localhost:8000/health e http://localhost:8000/ready

---

## Testes Automatizados

Executar a suíte rápida (**25 testes** determinísticos, sem chamadas à NVIDIA NIM, ~3s):

```bash
docker compose exec api pytest -m "not llm" -v -o cache_dir=/tmp/pytest_cache
```

Para detalhes de todos os **34 testes** (incluindo os 9 testes reais com LLMs `-m llm`), consulte [`tests/README.md`](tests/README.md).

---

## Documentação e Portal Interativo

Toda a documentação técnica, o guia de uso com capturas das telas reais e os resultados do benchmark estão publicados no **GitHub Pages**:

* **Acesso online:** [https://milamatos.github.io/agentic-rag-customer-support/](https://milamatos.github.io/agentic-rag-customer-support/)

O código-fonte do portal fica em **`docs/index.html`** (com seções modulares em `docs/sections/` e imagens em `docs/assets/`). Caso queira visualizar alterações localmente antes de publicar (é necessário um servidor HTTP estático para o carregamento dinâmico das seções):

```bash
python3 -m http.server 8080 -d docs
```

Acesse em seguida: http://localhost:8080

### Referências no Repositório

* **Portal Interativo (Visão Geral, Guia de Uso, Arquitetura, Agentes/Skills, RAG/BD, API/UI, Manutenção e Benchmark):** [`docs/index.html`](docs/index.html)
* **Relatórios de Benchmark (Etapa E6 — `v1 → v2` e bateria final 10x):** [`docs/E6/resultsv1_v2.md`](docs/E6/resultsv1_v2.md) e [`docs/E6/results_final.md`](docs/E6/results_final.md)
* **Suíte de Testes de Produção (`pytest`):** [`tests/README.md`](tests/README.md)
* **Infraestrutura de Benchmark, Datasets e Juiz Duplo:** isolados na branch `feat/eval-benchmark`
