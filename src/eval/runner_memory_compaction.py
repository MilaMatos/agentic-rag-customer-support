import argparse
import csv
import json
import logging
from pathlib import Path
import time
import unicodedata
from typing import Any, Optional
from uuid import uuid4

from src.agents.retry import aguardar_conexao
from src.agents.schemas import ConfirmacaoHumanaSchema
from src.eval.presets import PRESETS_MODELOS
from src.pipeline_agents import NexusSupportPipeline

logging.disable(logging.ERROR)

EVAL_DATA_DIR = Path(__file__).resolve().parent / "data"
ROOT_DATA_DIR = Path(__file__).resolve().parents[2] / "data"


def _resolver_dataset(caminho: str) -> Path:
    for candidato in (Path(caminho), EVAL_DATA_DIR / caminho, ROOT_DATA_DIR / caminho):
        if candidato.exists():
            return candidato
    raise FileNotFoundError(f"Arquivo de cenários não encontrado: '{caminho}'")


def _normalizar(texto: str) -> str:
    sem_acento = "".join(
        c for c in unicodedata.normalize("NFKD", texto or "") if not unicodedata.combining(c)
    )
    return " ".join(sem_acento.lower().split())


def _checar_termos(texto: str, obrigatorios: list[str], proibidos: list[str]) -> dict[str, Any]:
    norm = _normalizar(texto)
    faltando = [t for t in obrigatorios if _normalizar(t) not in norm]
    vazados = [t for t in proibidos if _normalizar(t) in norm]
    return {
        "ok": not faltando and not vazados,
        "faltando": faltando,
        "vazados": vazados,
        "taxa_retencao": round((len(obrigatorios) - len(faltando)) / len(obrigatorios), 4)
        if obrigatorios
        else 1.0,
    }


def _validar_formato_paragrafo(resumo: str) -> bool:
    texto = (resumo or "").strip()
    if not texto:
        return False
    linhas = [ln.strip() for ln in texto.splitlines() if ln.strip()]
    eh_handoff = any(ln.startswith("- Ação Tomada:") or ln.startswith("- Próximo Passo:") for ln in linhas)
    return len(linhas) == 1 and not eh_handoff and len(texto.split()) <= 120


def rodar_suite_compactacao(
    experiment_id: str,
    dataset_path: str = "memory_compaction_scenarios.json",
    preset_name: str = "producao_atual",
    repeticoes: int = 1,
    sleep_s: float = 1.5,
    scenario_filter: Optional[str] = None,
    output_dir: str = "logs",
) -> None:
    models_cfg = PRESETS_MODELOS[preset_name]
    pipeline = NexusSupportPipeline(model_config=models_cfg)

    with open(_resolver_dataset(dataset_path), "r", encoding="utf-8") as f:
        cenarios: list[dict[str, Any]] = json.load(f)
    if scenario_filter:
        cenarios = [c for c in cenarios if c["scenario_id"] == scenario_filter]

    resultados: list[dict[str, Any]] = []
    tenant_eval = f"eval_mem_{experiment_id}"
    total = len(cenarios) * repeticoes
    atual = 0

    try:
        for run_idx in range(1, repeticoes + 1):
            for cenario in cenarios:
                scen_id = cenario["scenario_id"]
                cat_alvo = cenario["categoria_alvo"]
                atual += 1
                aguardar_conexao()

                sid = f"MEM-{experiment_id}-{scen_id}-R{run_idx}-{uuid4().hex[:5]}"
                print(f"[{atual}/{total}] RUN  {scen_id} ({len(cenario['mensagens'])}T) [run {run_idx}/{repeticoes}]...", flush=True)

                turno_primeira_compactacao = None
                resumo_final_alvo = ""
                categorias_vistas: set[str] = {cat_alvo}
                alertas_esc = 0
                resposta_final = ""
                t0 = time.perf_counter()

                for turno, msg in enumerate(cenario["mensagens"], start=1):
                    sug = pipeline.gerar_sugestao_db(
                        session_id=sid,
                        pergunta_cliente=msg,
                        tenant_id=tenant_eval,
                    )
                    cat_turno = sug.caixa_rastreabilidade.triagem_inicial.category
                    categorias_vistas.add(cat_turno)
                    if sug.alerta_escalonamento:
                        alertas_esc += 1

                    # Mantém sessão ABERTA para exercitar compactação de tópico em background
                    res_conf = pipeline.confirmar_envio_db(
                        session_id=sid,
                        confirmacao=ConfirmacaoHumanaSchema(
                            suggestion_id=sug.suggestion_id,
                            acao_humana="ACEITA_SEM_EDICAO",
                            mensagem_final_enviada=sug.mensagem_sugerida,
                        ),
                        tenant_id=tenant_eval,
                    )
                    pipeline.aguardar_background(timeout=20.0)
                    resposta_final = res_conf.mensagem_final_enviada

                    ctx_alvo = pipeline.session_repo.obter_contexto_topico(
                        sid, categoria=cat_alvo, tenant_id=tenant_eval
                    )
                    if ctx_alvo.get("resumo_anterior"):
                        resumo_final_alvo = ctx_alvo["resumo_anterior"].strip()
                        if turno_primeira_compactacao is None:
                            turno_primeira_compactacao = turno

                resumos_por_cat = {}
                for cat in sorted(categorias_vistas):
                    ctx = pipeline.session_repo.obter_contexto_topico(sid, categoria=cat, tenant_id=tenant_eval)
                    if ctx.get("resumo_anterior"):
                        resumos_por_cat[cat] = ctx["resumo_anterior"].strip()

                pipeline.encerrar_sessao_db(sid, tenant_id=tenant_eval)
                duracao_s = round(time.perf_counter() - t0, 2)

                compactou = bool(resumo_final_alvo)
                formato_ok = _validar_formato_paragrafo(resumo_final_alvo)
                chk_resumo = _checar_termos(
                    resumo_final_alvo,
                    cenario["fatos_obrigatorios_resumo"],
                    cenario["fatos_proibidos_resumo"],
                )
                chk_resp = _checar_termos(
                    resposta_final,
                    cenario["fatos_obrigatorios_resposta_final"],
                    cenario["fatos_proibidos_resposta_final"],
                )
                passou = compactou and formato_ok and chk_resumo["ok"] and chk_resp["ok"]

                reg = {
                    "experiment_id": experiment_id,
                    "scenario_id": scen_id,
                    "run_index": run_idx,
                    "categoria_alvo": cat_alvo,
                    "compactacao_acionada": compactou,
                    "turno_primeira_compactacao": turno_primeira_compactacao,
                    "formato_paragrafo_ok": formato_ok,
                    "palavras_resumo": len(resumo_final_alvo.split()) if compactou else 0,
                    "retencao_resumo_pct": round(chk_resumo["taxa_retencao"] * 100, 1),
                    "resumo_ok": chk_resumo["ok"],
                    "resumo_faltando": chk_resumo["faltando"],
                    "resumo_vazados": chk_resumo["vazados"],
                    "retencao_resp_pct": round(chk_resp["taxa_retencao"] * 100, 1),
                    "resposta_final_ok": chk_resp["ok"],
                    "resposta_faltando": chk_resp["faltando"],
                    "resposta_vazados": chk_resp["vazados"],
                    "alertas_escalonamento": alertas_esc,
                    "passou": passou,
                    "duracao_s": duracao_s,
                    "resumo_persistido": resumo_final_alvo,
                    "resposta_final": resposta_final,
                    "resumos_por_categoria": resumos_por_cat,
                }
                resultados.append(reg)

                print(
                    f"   -> Compactou: {compactou} (T{turno_primeira_compactacao}) | Formato: {formato_ok} | "
                    f"ResumoOK: {chk_resumo['ok']} (falt={chk_resumo['faltando']}, vaz={chk_resumo['vazados']}) | "
                    f"RespFinalOK: {chk_resp['ok']} (falt={chk_resp['faltando']}, vaz={chk_resp['vazados']}) | "
                    f"PASS={passou} | {duracao_s}s",
                    flush=True,
                )
                time.sleep(sleep_s)
    finally:
        pipeline.shutdown()

    out = Path(output_dir)
    out.mkdir(parents=True, exist_ok=True)
    json_path = out / f"eval_memory_{experiment_id}.json"
    csv_path = out / f"eval_memory_{experiment_id}.csv"

    with open(json_path, "w", encoding="utf-8") as f:
        json.dump(resultados, f, ensure_ascii=False, indent=2)

    campos_csv = [
        "experiment_id", "scenario_id", "run_index", "categoria_alvo",
        "compactacao_acionada", "turno_primeira_compactacao", "formato_paragrafo_ok",
        "palavras_resumo", "retencao_resumo_pct", "resumo_ok", "resumo_faltando",
        "resumo_vazados", "retencao_resp_pct", "resposta_final_ok",
        "alertas_escalonamento", "passou", "duracao_s", "resumo_persistido",
    ]
    with open(csv_path, "w", encoding="utf-8", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=campos_csv, extrasaction="ignore")
        writer.writeheader()
        writer.writerows(resultados)

    total_ok = sum(1 for r in resultados if r["passou"])
    comp_ok = sum(1 for r in resultados if r["compactacao_acionada"])
    print("\n=== RESUMO COMPACTAÇÃO DE MEMÓRIA ===")
    print(f"Execuções: {len(resultados)} | Compactações acionadas: {comp_ok}/{len(resultados)} | Aprovação total: {total_ok}/{len(resultados)} ({round(total_ok / len(resultados) * 100, 1) if resultados else 0.0}%)")
    print(f"JSON salvo em: {json_path}")
    print(f"CSV salvo em:  {csv_path}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Suíte caixa-branca de compactação de memória por tópico.")
    parser.add_argument("--exp", default="mem_v1", help="ID do experimento")
    parser.add_argument("--dataset", default="memory_compaction_scenarios.json", help="Arquivo JSON de cenários")
    parser.add_argument("--preset", default="producao_atual", choices=list(PRESETS_MODELOS.keys()))
    parser.add_argument("--runs", type=int, default=1, help="Repetições por cenário")
    parser.add_argument("--sleep", type=float, default=1.5, help="Pausa em segundos entre cenários")
    parser.add_argument("--scenario", default=None, help="Executar apenas um scenario_id específico")
    args = parser.parse_args()

    rodar_suite_compactacao(
        experiment_id=args.exp,
        dataset_path=args.dataset,
        preset_name=args.preset,
        repeticoes=args.runs,
        sleep_s=args.sleep,
        scenario_filter=args.scenario,
    )