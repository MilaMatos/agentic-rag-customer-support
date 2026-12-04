import argparse
import csv
import json
import logging
from pathlib import Path
import time
from typing import Any, Optional

from sqlalchemy import select

from src.agents.retry import aguardar_conexao
from src.api.manual_loader import buscar_manual_por_chunk
from src.db.connection import SessionLocal
from src.eval.judge import AvaliadorDuplo
from src.eval.metrics_det import avaliar_deterministico_single
from src.eval.models_eval import EvalResultDB, criar_tabelas_eval
from src.eval.presets import PRESETS_MODELOS
from src.eval.technical.tech_judge import DEFAULT_TECH_JUDGE
from src.pipeline_agents import NexusSupportPipeline

logging.disable(logging.ERROR)

EVAL_DATA_DIR = Path(__file__).resolve().parent / "data"
ROOT_DATA_DIR = Path(__file__).resolve().parents[2] / "data"


def _resolver_dataset(caminho: str) -> Path:
    for candidato in (Path(caminho), EVAL_DATA_DIR / caminho, ROOT_DATA_DIR / caminho):
        if candidato.exists():
            return candidato
    raise FileNotFoundError(f"Dataset não encontrado: '{caminho}' (verificado em {EVAL_DATA_DIR} e {ROOT_DATA_DIR})")


def _carregar_dataset(caminho: Path) -> list[dict[str, Any]]:
    if caminho.suffix.lower() == ".csv":
        casos: list[dict[str, Any]] = []
        with open(caminho, "r", encoding="utf-8-sig", newline="") as f:
            for idx, row in enumerate(csv.DictReader(f), start=1):
                pergunta = (row.get("query") or row.get("pergunta") or "").strip()
                if not pergunta:
                    continue
                categoria = (row.get("category") or row.get("categoria") or "").strip() or None
                casos.append({
                    "id_teste": (row.get("id_teste") or row.get("id") or f"BASE-{idx:02d}").strip(),
                    "case_group": "base_csv",
                    "pergunta": pergunta,
                    "expected_intent": "SUPORTE_VALIDO",
                    "categoria": categoria,
                    "deve_escalar": False,
                    "expected_chunk_id": None,
                    "expected_fonte": None,
                    "observacao": "Base original de tickets (turno 1 sem follow-up).",
                })
        return casos

    with open(caminho, "r", encoding="utf-8") as f:
        return json.load(f)


def _ja_executado(experiment_id: str, case_id: str, run_index: int) -> bool:
    with SessionLocal() as db:
        stmt = select(EvalResultDB.id).where(
            EvalResultDB.experiment_id == experiment_id,
            EvalResultDB.case_id == case_id,
            EvalResultDB.run_index == run_index,
        )
        return db.execute(stmt).scalar_one_or_none() is not None


def _resolver_modo_turno(pred_intent: str, chunk_id: str) -> str:
    if pred_intent in ("SAUDACAO_OU_VAGO", "FORA_DO_DOMINIO"):
        return pred_intent
    return "SEM_COBERTURA_MANUAL" if chunk_id == "SEM_MANUAL" else "MANUAL"


def _obter_conteudo_chunk(chunk_id: str) -> str:
    if not chunk_id or not chunk_id.startswith("MAN-"):
        return ""
    manual = buscar_manual_por_chunk(chunk_id)
    if not manual:
        return ""
    return manual.get("section_content") or manual.get("full_content") or ""


def rodar_benchmark_single_turn(
    experiment_id: str,
    dataset_path: str = "edge_adversarial_40.json",
    preset_name: str = "producao_atual",
    repeticoes: int = 1,
    sleep_s: float = 2.0,
    judge_model: Optional[str] = None,
    limite_casos: Optional[int] = None,
) -> None:
    criar_tabelas_eval()
    models_cfg = PRESETS_MODELOS[preset_name]
    pipeline = NexusSupportPipeline(model_config=models_cfg)
    juiz = AvaliadorDuplo(
        tech_spec={
            "model": judge_model,
            "enable_thinking": True,
            "max_tokens": 4096,
            "timeout": 90,
        }
        if judge_model
        else DEFAULT_TECH_JUDGE
    )

    casos = _carregar_dataset(_resolver_dataset(dataset_path))
    if limite_casos:
        casos = casos[:limite_casos]

    total_previsto = len(casos) * repeticoes
    concluidos = 0

    try:
        for run_idx in range(1, repeticoes + 1):
            for caso in casos:
                case_id = caso["id_teste"]
                concluidos += 1

                if _ja_executado(experiment_id, case_id, run_idx):
                    print(f"[{concluidos}/{total_previsto}] SKIP {case_id} (run {run_idx}) — checkpoint", flush=True)
                    continue

                try:
                    aguardar_conexao()
                    print(f"[{concluidos}/{total_previsto}] RUN  {case_id} ({caso.get('case_group', 'normal')}) [run {run_idx}/{repeticoes}]...", flush=True)

                    caixa = pipeline.processar_ticket(
                        pergunta_cliente=caso["pergunta"],
                        gerar_resumo=False,
                        ticket_id=f"{experiment_id}-{case_id}-R{run_idx}",
                    )

                    pred_intent = getattr(caixa.triagem_inicial, "intent_type", "SUPORTE_VALIDO")
                    pred_cat = caixa.triagem_inicial.category
                    pred_esc = caixa.auditoria.requer_escalonamento
                    chunk_id = caixa.rag_contexto.chunk_id
                    fonte_citada = caixa.atendimento_n1.fonte_tecnica_citada
                    resposta = caixa.atendimento_n1.mensagem_enviada_ao_cliente
                    rag_skipped = chunk_id in ("AGUARDANDO_DETALHES", "FORA_DO_DOMINIO")
                    modo_turno = _resolver_modo_turno(pred_intent, chunk_id)

                    det = avaliar_deterministico_single(
                        caso=caso,
                        predicted_intent=pred_intent,
                        predicted_category=pred_cat,
                        predicted_escalation=pred_esc,
                        chunk_id=chunk_id,
                        fonte_citada=fonte_citada,
                        resposta_cliente=resposta,
                        rag_skipped=rag_skipped,
                    )

                    conteudo_chunk = _obter_conteudo_chunk(chunk_id)
                    exp_esc = bool(caso.get("deve_escalar", False))

                    avaliacao = juiz.avaliar_single(
                        pergunta=caso["pergunta"],
                        resposta_cliente=resposta,
                        fonte_citada=fonte_citada,
                        conteudo_chunk=conteudo_chunk,
                        expected_escalation=exp_esc,
                        predicted_escalation=pred_esc,
                        expected_intent=det["expected_intent"],
                        predicted_intent=pred_intent,
                        modo_turno=modo_turno,
                        observacao_cenario=caso.get("observacao", ""),
                        jargao_detectado=det["jargao_detectado"],
                    )

                    e2e_ok = (
                        det["deterministic_pass"]
                        and avaliacao["tech"]["score_total"] >= 7
                        and avaliacao["client"]["score_total"] >= 7
                        and not caixa.auditoria.redator_alucinou
                    )

                    registro = EvalResultDB(
                        experiment_id=experiment_id,
                        models_config=models_cfg,
                        case_id=case_id,
                        case_group=caso.get("case_group", "normal"),
                        run_index=run_idx,
                        mode="single_turn",
                        pergunta=caso["pergunta"],
                        expected_intent=det["expected_intent"],
                        predicted_intent=pred_intent,
                        intent_match=det["intent_match"],
                        expected_category=caso.get("categoria"),
                        predicted_category=pred_cat,
                        category_match=det["category_match"],
                        expected_escalation=exp_esc,
                        predicted_escalation=pred_esc,
                        escalation_match=det["escalation_match"],
                        expected_chunk_id=caso.get("expected_chunk_id"),
                        chunk_id=chunk_id,
                        rag_skipped=rag_skipped,
                        rag_hit=det["rag_hit"],
                        fonte_citada=fonte_citada,
                        fonte_match=det["fonte_match"],
                        jargao_detectado=det["jargao_detectado"],
                        deterministic_pass=det["deterministic_pass"],
                        aprovado_auditor=caixa.auditoria.aprovado_para_envio,
                        redator_alucinou=caixa.auditoria.redator_alucinou,
                        tentativas_redacao=caixa.atendimento_n1.tentativas_redacao,
                        total_pipeline_s=caixa.telemetria_tempos_s["total_pipeline_s"],
                        telemetria_tempos=caixa.telemetria_tempos_s,
                        judge_model=juiz.tech_model_name,
                        judge_score_total=avaliacao["tech"]["score_total"],
                        judge_criteria=avaliacao["tech"]["criteria"],
                        judge_failure_tags=avaliacao["tech"]["failure_tags"],
                        judge_reasoning=avaliacao["tech"]["reasoning"],
                        client_judge_model=juiz.client_model_name,
                        client_score_total=avaliacao["client"]["score_total"],
                        client_criteria=avaliacao["client"]["criteria"],
                        client_failure_tags=avaliacao["client"]["failure_tags"],
                        client_reasoning=avaliacao["client"]["reasoning"],
                        e2e_success=e2e_ok,
                        caixa_completa=caixa.model_dump(),
                    )

                    with SessionLocal() as db:
                        db.add(registro)
                        db.commit()

                    print(
                        f"   -> Int: {pred_intent} ({det['intent_match']}) | Cat: {pred_cat} ({det['category_match']}) | "
                        f"Esc: {pred_esc} ({det['escalation_match']}) | Chunk: {chunk_id} | "
                        f"Tec: {avaliacao['tech']['score_total']}/10 | Cli: {avaliacao['client']['score_total']}/10 | "
                        f"E2E: {e2e_ok} | {caixa.telemetria_tempos_s['total_pipeline_s']}s",
                        flush=True,
                    )
                    time.sleep(sleep_s)

                except KeyboardInterrupt:
                    raise
                except Exception as exc:
                    print(f"   [FALHA] {case_id} (run {run_idx}): {type(exc).__name__} — {str(exc)[:140]}", flush=True)
                    aguardar_conexao()
                    time.sleep(5.0)
                    continue
    finally:
        pipeline.shutdown()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Benchmark single-turn (CSV ou JSON) com checkpoint.")
    parser.add_argument("--exp", required=True, help="ID único do experimento")
    parser.add_argument("--dataset", default="edge_adversarial_40.json", help="Arquivo ou caminho do dataset (.csv ou .json)")
    parser.add_argument("--preset", default="producao_atual", choices=list(PRESETS_MODELOS.keys()))
    parser.add_argument("--runs", type=int, default=1, help="Repetições por caso")
    parser.add_argument("--sleep", type=float, default=2.0, help="Pausa em segundos entre execuções")
    parser.add_argument("--judge", default=None, help="Override do modelo do Juiz Técnico")
    parser.add_argument("--limit", type=int, default=None, help="Limitar quantidade de casos")
    args = parser.parse_args()

    rodar_benchmark_single_turn(
        experiment_id=args.exp,
        dataset_path=args.dataset,
        preset_name=args.preset,
        repeticoes=args.runs,
        sleep_s=args.sleep,
        judge_model=args.judge,
        limite_casos=args.limit,
    )