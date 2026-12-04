import argparse
import json
import logging
from pathlib import Path
import time
from typing import Any, Optional
from uuid import uuid4

from sqlalchemy import select

from src.agents.retry import aguardar_conexao
from src.agents.schemas import ConfirmacaoHumanaSchema
from src.db.connection import SessionLocal
from src.eval.judge import AvaliadorDuplo
from src.eval.metrics_det import detectar_jargao_interno, detectar_saudacao_repetida
from src.eval.models_eval import EvalMultiTurnResultDB, criar_tabelas_eval
from src.eval.presets import PRESETS_MODELOS
from src.eval.technical.tech_judge import DEFAULT_TECH_JUDGE
from src.pipeline_agents import NexusSupportPipeline
from src.api.manual_loader import buscar_manual_por_chunk

logging.disable(logging.ERROR)

EVAL_DATA_DIR = Path(__file__).resolve().parent / "data"
ROOT_DATA_DIR = Path(__file__).resolve().parents[2] / "data"


def _resolver_dataset(caminho: str) -> Path:
    for candidato in (Path(caminho), EVAL_DATA_DIR / caminho, ROOT_DATA_DIR / caminho):
        if candidato.exists():
            return candidato
    raise FileNotFoundError(f"Arquivo de cenários não encontrado: '{caminho}' (verificado em {EVAL_DATA_DIR} e {ROOT_DATA_DIR})")


def _carregar_cenarios(caminho: str, scenario_filter: Optional[str] = None) -> list[dict[str, Any]]:
    with open(_resolver_dataset(caminho), "r", encoding="utf-8") as f:
        cenarios = json.load(f)
    if scenario_filter:
        cenarios = [c for c in cenarios if c["scenario_id"] == scenario_filter]
    return cenarios

def _montar_manuais_sessao(turnos_detalhe: list[dict[str, Any]]) -> str:
    vistos: set[str] = set()
    blocos: list[str] = []
    for t in turnos_detalhe:
        cid = t.get("chunk_id", "")
        if not cid or not cid.startswith("MAN-") or cid in vistos:
            continue
        vistos.add(cid)
        manual = buscar_manual_por_chunk(cid)
        texto = (manual.get("section_content") or manual.get("full_content") or "") if manual else ""
        if texto:
            blocos.append(f"[{cid}]\n{texto}")
    return "\n\n---\n\n".join(blocos)


def _ja_executado(experiment_id: str, scenario_id: str, run_index: int) -> bool:
    with SessionLocal() as db:
        stmt = select(EvalMultiTurnResultDB.id).where(
            EvalMultiTurnResultDB.experiment_id == experiment_id,
            EvalMultiTurnResultDB.scenario_id == scenario_id,
            EvalMultiTurnResultDB.run_index == run_index,
        )
        return db.execute(stmt).scalar_one_or_none() is not None


def rodar_benchmark_multiturn(
    experiment_id: str,
    dataset_path: str = "multiturn_scenarios.json",
    preset_name: str = "producao_atual",
    repeticoes: int = 1,
    sleep_s: float = 2.0,
    judge_model: Optional[str] = None,
    scenario_filter: Optional[str] = None,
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

    cenarios = _carregar_cenarios(dataset_path, scenario_filter=scenario_filter)
    total = len(cenarios) * repeticoes
    atual = 0
    tenant_eval = f"eval_mt_{experiment_id}"

    try:
        for run_idx in range(1, repeticoes + 1):
            for cenario in cenarios:
                scen_id = cenario["scenario_id"]
                atual += 1

                if _ja_executado(experiment_id, scen_id, run_idx):
                    print(f"[{atual}/{total}] SKIP {scen_id} (run {run_idx}) — checkpoint", flush=True)
                    continue

                try:
                    aguardar_conexao()
                    sid = f"MT-{experiment_id}-{scen_id}-R{run_idx}-{uuid4().hex[:5]}"
                    print(f"[{atual}/{total}] RUN  {scen_id} ({len(cenario['mensagens'])}T) [run {run_idx}/{repeticoes}]...", flush=True)

                    linhas_chat: list[str] = []
                    respostas_n1: list[str] = []
                    turnos_detalhe: list[dict[str, Any]] = []
                    latencias: list[float] = []
                    cache_hits = 0
                    rag_skips = 0
                    escalou = False
                    handoff_summary = None

                    for turno, mensagem_cliente in enumerate(cenario["mensagens"], start=1):
                        sug = pipeline.gerar_sugestao_db(
                            session_id=sid,
                            pergunta_cliente=mensagem_cliente,
                            tenant_id=tenant_eval,
                        )
                        caixa = sug.caixa_rastreabilidade
                        lat_turno = caixa.telemetria_tempos_s.get("total_pipeline_s", 0.0)
                        latencias.append(lat_turno)

                        chunk_id = caixa.rag_contexto.chunk_id
                        if caixa.rag_contexto.reutilizado_do_cache:
                            cache_hits += 1
                        if chunk_id in ("AGUARDANDO_DETALHES", "FORA_DO_DOMINIO"):
                            rag_skips += 1

                        acao = "ESCALADA_N2" if sug.alerta_escalonamento else "ACEITA_SEM_EDICAO"
                        res_conf = pipeline.confirmar_envio_db(
                            session_id=sid,
                            confirmacao=ConfirmacaoHumanaSchema(
                                suggestion_id=sug.suggestion_id,
                                acao_humana=acao,
                                mensagem_final_enviada=sug.mensagem_sugerida,
                            ),
                            tenant_id=tenant_eval,
                        )
                        pipeline.aguardar_background()

                        linhas_chat.append(f"[T{turno}] CLIENTE: {mensagem_cliente}")
                        linhas_chat.append(f"[T{turno}] ATENDENTE: {res_conf.mensagem_final_enviada}")
                        respostas_n1.append(res_conf.mensagem_final_enviada)

                        turnos_detalhe.append({
                            "turno": turno,
                            "intent_type": getattr(caixa.triagem_inicial, "intent_type", "SUPORTE_VALIDO"),
                            "categoria": caixa.triagem_inicial.category,
                            "is_followup": caixa.triagem_inicial.is_followup,
                            "chunk_id": chunk_id,
                            "cache_hit": caixa.rag_contexto.reutilizado_do_cache,
                            "alerta_escalonamento": sug.alerta_escalonamento,
                            "latencia_s": lat_turno,
                        })

                        if res_conf.status_sessao == "ESCALADA_N2":
                            escalou = True
                            handoff_summary = res_conf.handoff_summary
                            break

                    pipeline.encerrar_sessao_db(sid, tenant_id=tenant_eval)
                    transcricao = "\n".join(linhas_chat)
                    jargao = any(detectar_jargao_interno(r) for r in respostas_n1)
                    saud_rep = detectar_saudacao_repetida(respostas_n1)

                    manuais_usados = _montar_manuais_sessao(turnos_detalhe)
                    avaliacao = juiz.avaliar_multiturn(
                        descricao_cenario=cenario["descricao"],
                        transcricao=transcricao,
                        expected_escalation=cenario["expected_escalation"],
                        final_escalated=escalou,
                        handoff_summary=handoff_summary or "",
                        jargao_detectado=jargao,
                        saudacao_repetida=saud_rep,
                        manuais_usados=manuais_usados,
                    )

                    esc_ok = escalou == cenario["expected_escalation"]
                    e2e_ok = (
                        esc_ok
                        and not jargao
                        and avaliacao["tech"]["score_total"] >= 7
                        and avaliacao["client"]["score_total"] >= 7
                    )

                    lat_total = round(sum(latencias), 3)
                    lat_media = round(lat_total / len(latencias), 3) if latencias else 0.0

                    registro = EvalMultiTurnResultDB(
                        experiment_id=experiment_id,
                        models_config=models_cfg,
                        scenario_id=scen_id,
                        categoria_principal=cenario["categoria"],
                        run_index=run_idx,
                        session_id=sid,
                        total_turnos=len(turnos_detalhe),
                        expected_escalation=cenario["expected_escalation"],
                        final_escalated=escalou,
                        escalation_match=esc_ok,
                        cache_hits=cache_hits,
                        rag_skips=rag_skips,
                        jargao_detectado=jargao,
                        saudacao_repetida=saud_rep,
                        latencia_media_turno_s=lat_media,
                        latencia_total_s=lat_total,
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
                        transcricao=transcricao,
                        handoff_summary=handoff_summary,
                        turnos_detalhe=turnos_detalhe,
                    )
                    with SessionLocal() as db:
                        db.add(registro)
                        db.commit()

                    print(
                        f"   -> Turnos: {len(turnos_detalhe)}/{len(cenario['mensagens'])} | Esc: {escalou} (OK={esc_ok}) | "
                        f"Cache: {cache_hits} | SkipRAG: {rag_skips} | SaudRep: {saud_rep} | "
                        f"Tec: {avaliacao['tech']['score_total']}/10 | Cli: {avaliacao['client']['score_total']}/10 | "
                        f"E2E: {e2e_ok} | Média: {lat_media}s",
                        flush=True,
                    )
                    time.sleep(sleep_s)

                except KeyboardInterrupt:
                    raise
                except Exception as exc:
                    print(f"   [FALHA] {scen_id} (run {run_idx}): {type(exc).__name__} — {str(exc)[:140]}", flush=True)
                    aguardar_conexao()
                    time.sleep(5.0)
                    continue
    finally:
        pipeline.shutdown()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Benchmark multi-turno determinístico (1 a 8 turnos) com checkpoint.")
    parser.add_argument("--exp", required=True, help="ID único do experimento")
    parser.add_argument("--dataset", default="multiturn_scenarios.json", help="Arquivo ou caminho dos cenários JSON")
    parser.add_argument("--preset", default="producao_atual", choices=list(PRESETS_MODELOS.keys()))
    parser.add_argument("--runs", type=int, default=1, help="Repetições por cenário")
    parser.add_argument("--sleep", type=float, default=2.0, help="Pausa em segundos entre conversas")
    parser.add_argument("--judge", default=None, help="Override do modelo do Juiz Técnico")
    parser.add_argument("--scenario", default=None, help="Filtrar apenas um scenario_id específico")
    args = parser.parse_args()

    rodar_benchmark_multiturn(
        experiment_id=args.exp,
        dataset_path=args.dataset,
        preset_name=args.preset,
        repeticoes=args.runs,
        sleep_s=args.sleep,
        judge_model=args.judge,
        scenario_filter=args.scenario,
    )