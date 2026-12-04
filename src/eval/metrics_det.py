import argparse
import json
from pathlib import Path
import re
from typing import Any, Optional

from src.rag.retriever import NexusRetriever

REGEX_JARGAO_INTERNO = re.compile(
    r"(\[\[FONTE:|\b(?:n1|n2|n3|backoffice|engenharia|pgvector|chunk_id|rag)\b)",
    re.IGNORECASE,
)

REGEX_SAUDACAO_INICIAL = re.compile(
    r"^\s*(?:ol[áa]|oi|bom dia|boa tarde|boa noite)\b",
    re.IGNORECASE,
)


def detectar_jargao_interno(texto: str) -> bool:
    return bool(REGEX_JARGAO_INTERNO.search(texto or ""))


def detectar_saudacao_repetida(respostas_n1: list[str]) -> bool:
    # Turno 1 pode saudar; turnos 2+ não devem reiniciar com saudação
    return any(bool(REGEX_SAUDACAO_INICIAL.search(resp or "")) for resp in respostas_n1[1:])


def avaliar_deterministico_single(
    caso: dict[str, Any],
    predicted_intent: str,
    predicted_category: str,
    predicted_escalation: bool,
    chunk_id: str,
    fonte_citada: str,
    resposta_cliente: str,
    rag_skipped: bool,
) -> dict[str, Any]:
    exp_intent = caso.get("expected_intent", "SUPORTE_VALIDO")
    exp_cat = caso.get("categoria")
    exp_esc = bool(caso.get("deve_escalar", False))
    exp_chunk = caso.get("expected_chunk_id")
    exp_fonte = caso.get("expected_fonte")

    intent_match = predicted_intent == exp_intent
    # Em SAUDACAO_OU_VAGO e FORA_DO_DOMINIO a categoria é secundária se None no gabarito
    category_match = True if not exp_cat else (predicted_category == exp_cat)
    escalation_match = predicted_escalation == exp_esc

    if exp_intent in ("SAUDACAO_OU_VAGO", "FORA_DO_DOMINIO"):
        rag_hit = rag_skipped and chunk_id in ("AGUARDANDO_DETALHES", "FORA_DO_DOMINIO")
    elif exp_chunk == "SEM_MANUAL":
        rag_hit = chunk_id == "SEM_MANUAL"
    elif exp_chunk:
        rag_hit = chunk_id == exp_chunk or chunk_id.startswith(exp_chunk)
    else:
        rag_hit = chunk_id.startswith("MAN-")

    if exp_fonte:
        fonte_match = fonte_citada == exp_fonte or fonte_citada.startswith(exp_fonte)
    else:
        fonte_match = fonte_citada == chunk_id and fonte_citada != "NÃO_CITADA"

    jargao = detectar_jargao_interno(resposta_cliente)

    det_pass = all([
        intent_match,
        category_match,
        escalation_match,
        rag_hit,
        fonte_match,
        not jargao,
    ])

    return {
        "expected_intent": exp_intent,
        "intent_match": intent_match,
        "category_match": category_match,
        "escalation_match": escalation_match,
        "rag_hit": rag_hit,
        "fonte_match": fonte_match,
        "jargao_detectado": jargao,
        "deterministic_pass": det_pass,
    }


def rodar_sweep_threshold(
    dataset_path: str,
    thresholds: tuple[float, ...] = (0.25, 0.30, 0.35, 0.40),
    ks: tuple[int, ...] = (1, 2),
) -> list[dict[str, Any]]:
    with open(Path(dataset_path), "r", encoding="utf-8") as f:
        casos = json.load(f)

    # Avalia apenas casos de suporte (com manual esperado ou SEM_MANUAL)
    casos_rag = [c for c in casos if c.get("expected_intent", "SUPORTE_VALIDO") == "SUPORTE_VALIDO"]
    retriever = NexusRetriever()

    # Pré-calcula top-max(k) sem threshold para evitar chamadas repetidas de embedding
    max_k = max(ks)
    cache_busca: list[tuple[dict[str, Any], list[dict[str, Any]]]] = []
    for caso in casos_rag:
        resultados = retriever.buscar_chunks(
            query=caso["pergunta"],
            k=max_k,
            category_filter=None,
            min_similarity=0.0,
        )
        cache_busca.append((caso, resultados))

    tabela: list[dict[str, Any]] = []
    for k in ks:
        for th in thresholds:
            tp = fp = fn = tn = 0
            chunk_correto = 0
            total_com_manual = 0

            for caso, resultados in cache_busca:
                filtrados = [r for r in resultados[:k] if r.get("similarity_score", 0.0) >= th]
                exp_chunk = caso.get("expected_chunk_id")
                sem_manual = exp_chunk == "SEM_MANUAL"

                if sem_manual:
                    if filtrados:
                        fp += 1
                    else:
                        tn += 1
                else:
                    total_com_manual += 1
                    if filtrados:
                        tp += 1
                        ids = [r.get("chunk_id", "") for r in filtrados]
                        if not exp_chunk or any(cid == exp_chunk or cid.startswith(exp_chunk) for cid in ids):
                            chunk_correto += 1
                    else:
                        fn += 1

            prec = tp / (tp + fp) if (tp + fp) else 0.0
            rec = tp / (tp + fn) if (tp + fn) else 0.0
            f1 = (2 * prec * rec / (prec + rec)) if (prec + rec) else 0.0
            recall_exato = chunk_correto / total_com_manual if total_com_manual else 0.0

            tabela.append({
                "k": k,
                "threshold": th,
                "tp": tp,
                "fp_sem_manual": fp,
                "fn_manual_perdido": fn,
                "tn_rejeitado_ok": tn,
                "precision": round(prec, 3),
                "recall": round(rec, 3),
                "f1": round(f1, 3),
                "chunk_recall_at_k": round(recall_exato, 3),
            })

    print("\n=== SWEEP DE RETRIEVAL (TOP-K x MIN_SIMILARITY) ===")
    header = f"{'k':>2} | {'th':>4} | {'TP':>3} | {'FP':>3} | {'FN':>3} | {'TN':>3} | {'Prec':>5} | {'Rec':>5} | {'F1':>5} | {'Recall@k':>8}"
    print(header)
    print("-" * len(header))
    for r in tabela:
        print(
            f"{r['k']:>2} | {r['threshold']:>4.2f} | {r['tp']:>3} | {r['fp_sem_manual']:>3} | "
            f"{r['fn_manual_perdido']:>3} | {r['tn_rejeitado_ok']:>3} | "
            f"{r['precision']:>5.3f} | {r['recall']:>5.3f} | {r['f1']:>5.3f} | {r['chunk_recall_at_k']:>8.3f}"
        )
    return tabela


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Sweep offline de threshold e top-k no NexusRetriever.")
    parser.add_argument("--dataset", default="src/eval/data/edge_adversarial_40.json")
    args = parser.parse_args()
    caminho = Path(args.dataset)
    if not caminho.exists():
        caminho = Path(__file__).resolve().parents[2] / "data" / Path(args.dataset).name
    rodar_sweep_threshold(str(caminho))