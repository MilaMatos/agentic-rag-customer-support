import argparse
from collections import Counter
from pathlib import Path
from typing import Optional
import pandas as pd

from src.db.connection import engine


def _f1_escalonamento(df: pd.DataFrame, col_exp: str, col_pred: str) -> dict[str, float | int]:
    tp = int(((df[col_exp]) & (df[col_pred])).sum())
    fp = int(((~df[col_exp]) & (df[col_pred])).sum())
    fn = int(((df[col_exp]) & (~df[col_pred])).sum())
    tn = int(((~df[col_exp]) & (~df[col_pred])).sum())
    prec = tp / (tp + fp) if (tp + fp) else 1.0
    rec = tp / (tp + fn) if (tp + fn) else 1.0
    f1 = (2 * prec * rec / (prec + rec)) if (prec + rec) else 0.0
    return {"TP": tp, "FP": fp, "FN": fn, "TN": tn, "Prec": round(prec * 100, 1), "Rec": round(rec * 100, 1), "F1": round(f1 * 100, 1)}


def _imprimir_ranking_tags(df: pd.DataFrame) -> None:
    contador: Counter[str] = Counter()
    for col in ("judge_failure_tags", "client_failure_tags"):
        if col not in df.columns:
            continue
        for tags in df[col].dropna():
            if isinstance(tags, list):
                contador.update(tags)
    print("\n--- TOP FAILURE TAGS ---")
    if not contador:
        print("  Nenhuma falha registrada.")
        return
    for tag, qtd in contador.most_common():
        print(f"  {tag:<28}: {qtd}")


def _imprimir_criterios_medios(df: pd.DataFrame, col: str, titulo: str) -> None:
    if col not in df.columns or df[col].dropna().empty:
        return
    medias = pd.json_normalize(df[col]).mean().round(2)
    print(f"\n--- {titulo} (0 a 2) ---")
    for k, v in medias.items():
        print(f"  {k:<28}: {v:.2f}")


def relatorio_single(experiment_id: Optional[str] = None, exportar_csv: Optional[str] = None) -> None:
    query = "SELECT * FROM eval_results"
    params = {}
    if experiment_id:
        query += " WHERE experiment_id = %(exp)s"
        params["exp"] = experiment_id

    df = pd.read_sql(query, engine, params=params)
    if df.empty:
        print("Nenhum resultado em eval_results.")
        return

    print("\n=== SINGLE-TURN: RESUMO POR EXPERIMENTO ===")
    resumo = df.groupby("experiment_id").agg(
        execucoes=("id", "count"),
        intent_pct=("intent_match", lambda s: round(s.mean() * 100, 1)),
        cat_pct=("category_match", lambda s: round(s.mean() * 100, 1)),
        rag_hit_pct=("rag_hit", lambda s: round(s.mean() * 100, 1)),
        fonte_pct=("fonte_match", lambda s: round(s.mean() * 100, 1)),
        esc_pct=("escalation_match", lambda s: round(s.mean() * 100, 1)),
        aluc_pct=("redator_alucinou", lambda s: round(s.mean() * 100, 1)),
        jargao_pct=("jargao_detectado", lambda s: round(s.mean() * 100, 1)),
        e2e_pct=("e2e_success", lambda s: round(s.mean() * 100, 1)),
        tec_med=("judge_score_total", lambda s: round(s.mean(), 2)),
        cli_med=("client_score_total", lambda s: round(s.mean(), 2)),
        p50_s=("total_pipeline_s", lambda s: round(s.quantile(0.50), 2)),
        p95_s=("total_pipeline_s", lambda s: round(s.quantile(0.95), 2)),
    )
    print(resumo.to_string())

    print("\n=== SINGLE-TURN: QUEBRA POR GRUPO (case_group) ===")
    por_grupo = df.groupby(["experiment_id", "case_group"]).agg(
        n=("id", "count"),
        intent_pct=("intent_match", lambda s: round(s.mean() * 100, 1)),
        rag_hit_pct=("rag_hit", lambda s: round(s.mean() * 100, 1)),
        esc_pct=("escalation_match", lambda s: round(s.mean() * 100, 1)),
        e2e_pct=("e2e_success", lambda s: round(s.mean() * 100, 1)),
        tec_med=("judge_score_total", lambda s: round(s.mean(), 2)),
        cli_med=("client_score_total", lambda s: round(s.mean(), 2)),
    )
    print(por_grupo.to_string())

    for exp_id, sub in df.groupby("experiment_id"):
        print(f"\n=== DIAGNÓSTICO DETALHADO: {exp_id} ===")
        print("Matriz de Escalonamento:", _f1_escalonamento(sub, "expected_escalation", "predicted_escalation"))
        _imprimir_criterios_medios(sub, "judge_criteria", "Critérios Juiz Técnico")
        _imprimir_criterios_medios(sub, "client_criteria", "Critérios Juiz Cliente")
        _imprimir_ranking_tags(sub)

    if exportar_csv:
        saida = Path(exportar_csv)
        saida.parent.mkdir(parents=True, exist_ok=True)
        df.drop(columns=["caixa_completa"]).to_csv(saida, index=False)
        print(f"\nCSV salvo em: {saida.resolve()}")


def relatorio_multiturn(experiment_id: Optional[str] = None, exportar_csv: Optional[str] = None) -> None:
    query = "SELECT * FROM eval_multiturn_results"
    params = {}
    if experiment_id:
        query += " WHERE experiment_id = %(exp)s"
        params["exp"] = experiment_id

    df = pd.read_sql(query, engine, params=params)
    if df.empty:
        print("Nenhum resultado em eval_multiturn_results.")
        return

    print("\n=== MULTI-TURN: RESUMO POR EXPERIMENTO ===")
    resumo = df.groupby("experiment_id").agg(
        conversas=("id", "count"),
        turnos_med=("total_turnos", lambda s: round(s.mean(), 2)),
        esc_pct=("escalation_match", lambda s: round(s.mean() * 100, 1)),
        cache_med=("cache_hits", lambda s: round(s.mean(), 2)),
        skip_med=("rag_skips", lambda s: round(s.mean(), 2)),
        saud_rep_pct=("saudacao_repetida", lambda s: round(s.mean() * 100, 1)),
        e2e_pct=("e2e_success", lambda s: round(s.mean() * 100, 1)),
        tec_med=("judge_score_total", lambda s: round(s.mean(), 2)),
        cli_med=("client_score_total", lambda s: round(s.mean(), 2)),
        lat_med_s=("latencia_media_turno_s", lambda s: round(s.mean(), 2)),
        lat_p95_s=("latencia_media_turno_s", lambda s: round(s.quantile(0.95), 2)),
    )
    print(resumo.to_string())

    print("\n=== MULTI-TURN: POR CENÁRIO ===")
    por_cen = df.groupby(["experiment_id", "scenario_id"]).agg(
        runs=("id", "count"),
        turnos=("total_turnos", lambda s: round(s.mean(), 1)),
        esc_pct=("escalation_match", lambda s: round(s.mean() * 100, 1)),
        e2e_pct=("e2e_success", lambda s: round(s.mean() * 100, 1)),
        tec_med=("judge_score_total", lambda s: round(s.mean(), 2)),
        cli_med=("client_score_total", lambda s: round(s.mean(), 2)),
        lat_s=("latencia_media_turno_s", lambda s: round(s.mean(), 2)),
    )
    print(por_cen.to_string())

    for exp_id, sub in df.groupby("experiment_id"):
        print(f"\n=== DIAGNÓSTICO MULTI-TURN: {exp_id} ===")
        _imprimir_criterios_medios(sub, "judge_criteria", "Critérios Juiz Técnico")
        _imprimir_criterios_medios(sub, "client_criteria", "Critérios Juiz Cliente")
        _imprimir_ranking_tags(sub)

    if exportar_csv:
        saida = Path(exportar_csv)
        saida.parent.mkdir(parents=True, exist_ok=True)
        df.drop(columns=["turnos_detalhe"]).to_csv(saida, index=False)
        print(f"\nCSV salvo em: {saida.resolve()}")


def inspecionar_detalhes(modo: str, experiment_id: str, limite: int = 15, apenas_falhas: bool = False) -> None:
    tabela = "eval_multiturn_results" if modo == "multi" else "eval_results"
    filtro = " AND e2e_success = FALSE" if apenas_falhas else ""
    query = f"SELECT * FROM {tabela} WHERE experiment_id = %(exp)s{filtro} ORDER BY id ASC LIMIT %(lim)s"
    df = pd.read_sql(query, engine, params={"exp": experiment_id, "lim": limite})
    if df.empty:
        print("Nenhum registro encontrado para os filtros informados.")
        return

    for _, row in df.iterrows():
        print("\n" + "=" * 95)
        if modo == "single":
            caixa = row["caixa_completa"] or {}
            atend = caixa.get("atendimento_n1", {})
            aud = caixa.get("auditoria", {})
            print(
                f"[{row['case_id']} | {row['case_group']} | Run {row['run_index']}] E2E={row['e2e_success']} | "
                f"Int: {row['predicted_intent']} (Esp: {row['expected_intent']}) | "
                f"Cat: {row['predicted_category']} (Esp: {row['expected_category']}) | "
                f"Esc: {row['predicted_escalation']} (Esp: {row['expected_escalation']})"
            )
            print(f"Chunk: {row['chunk_id']} (Esp: {row['expected_chunk_id']}) | Fonte: {row['fonte_citada']} | Jargão: {row['jargao_detectado']} | Tempo: {row['total_pipeline_s']}s")
            print(f"Pergunta: {row['pergunta']}")
            print(f"Resposta N1: {atend.get('mensagem_enviada_ao_cliente', '')}")
            print(f"Auditor: {aud.get('analise_raciocinio', '')}")
            print(f"Juiz Técnico ({row['judge_score_total']}/10 | Tags={row['judge_failure_tags']}): {row['judge_reasoning']}")
            print(f"Juiz Cliente ({row['client_score_total']}/10 | Tags={row['client_failure_tags']}): {row['client_reasoning']}")
        else:
            print(
                f"[{row['scenario_id']} | Run {row['run_index']}] E2E={row['e2e_success']} | "
                f"Turnos: {row['total_turnos']} | Esc: {row['final_escalated']} (Esp: {row['expected_escalation']}) | "
                f"Cache: {row['cache_hits']} | SaudRep: {row['saudacao_repetida']} | Média: {row['latencia_media_turno_s']}s"
            )
            print(f"Transcrição:\n{row['transcricao']}")
            if row["handoff_summary"]:
                print(f"\nHandoff N2:\n{row['handoff_summary']}")
            print(f"\nJuiz Técnico ({row['judge_score_total']}/10 | Tags={row['judge_failure_tags']}): {row['judge_reasoning']}")
            print(f"Juiz Cliente ({row['client_score_total']}/10 | Tags={row['client_failure_tags']}): {row['client_reasoning']}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Relatório estatístico dos benchmarks no PostgreSQL.")
    parser.add_argument("--modo", default="single", choices=["single", "multi"])
    parser.add_argument("--exp", default=None)
    parser.add_argument("--csv", default=None)
    parser.add_argument("--detalhe", action="store_true", help="Imprime conversas, respostas e raciocínio")
    parser.add_argument("--falhas", action="store_true", help="No modo --detalhe, mostra apenas casos com e2e_success=False")
    parser.add_argument("--limit", type=int, default=15, help="Limite de registros no modo --detalhe")
    args = parser.parse_args()

    if args.detalhe:
        if not args.exp:
            raise ValueError("Informe --exp ao usar --detalhe.")
        inspecionar_detalhes(modo=args.modo, experiment_id=args.exp, limite=args.limit, apenas_falhas=args.falhas)
    elif args.modo == "multi":
        relatorio_multiturn(experiment_id=args.exp, exportar_csv=args.csv)
    else:
        relatorio_single(experiment_id=args.exp, exportar_csv=args.csv)