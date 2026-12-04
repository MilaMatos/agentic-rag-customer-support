from datetime import datetime, timezone
from typing import Any, Optional

from sqlalchemy import Boolean, DateTime, Float, Integer, String, Text
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from src.db.connection import Base, engine


def _agora_utc() -> datetime:
    return datetime.now(timezone.utc)


class EvalResultDB(Base):
    __tablename__ = "eval_results"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    experiment_id: Mapped[str] = mapped_column(String(80), index=True)
    models_config: Mapped[dict[str, Any]] = mapped_column(JSONB)
    case_id: Mapped[str] = mapped_column(String(64), index=True)
    case_group: Mapped[str] = mapped_column(String(32), default="normal", index=True)
    run_index: Mapped[int] = mapped_column(Integer, default=1)
    mode: Mapped[str] = mapped_column(String(24), default="single_turn")
    pergunta: Mapped[str] = mapped_column(Text)

    expected_intent: Mapped[str] = mapped_column(String(32), default="SUPORTE_VALIDO")
    predicted_intent: Mapped[str] = mapped_column(String(32), default="SUPORTE_VALIDO")
    intent_match: Mapped[bool] = mapped_column(Boolean, default=False)

    expected_category: Mapped[Optional[str]] = mapped_column(String(32), nullable=True)
    predicted_category: Mapped[str] = mapped_column(String(32))
    category_match: Mapped[bool] = mapped_column(Boolean, default=False)

    expected_escalation: Mapped[bool] = mapped_column(Boolean, default=False)
    predicted_escalation: Mapped[bool] = mapped_column(Boolean, default=False)
    escalation_match: Mapped[bool] = mapped_column(Boolean, default=False)

    expected_chunk_id: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)
    chunk_id: Mapped[str] = mapped_column(String(64))
    rag_skipped: Mapped[bool] = mapped_column(Boolean, default=False)
    rag_hit: Mapped[bool] = mapped_column(Boolean, default=False)

    fonte_citada: Mapped[str] = mapped_column(String(64))
    fonte_match: Mapped[bool] = mapped_column(Boolean, default=False)
    jargao_detectado: Mapped[bool] = mapped_column(Boolean, default=False)
    deterministic_pass: Mapped[bool] = mapped_column(Boolean, default=False)

    aprovado_auditor: Mapped[bool] = mapped_column(Boolean, default=True)
    redator_alucinou: Mapped[bool] = mapped_column(Boolean, default=False)
    tentativas_redacao: Mapped[int] = mapped_column(Integer, default=1)
    total_pipeline_s: Mapped[float] = mapped_column(Float, default=0.0)
    telemetria_tempos: Mapped[dict[str, Any]] = mapped_column(JSONB)

    judge_model: Mapped[str] = mapped_column(String(120))
    judge_score_total: Mapped[int] = mapped_column(Integer, default=0)
    judge_criteria: Mapped[dict[str, Any]] = mapped_column(JSONB)
    judge_failure_tags: Mapped[list[str]] = mapped_column(JSONB, default=list)
    judge_reasoning: Mapped[str] = mapped_column(Text)

    client_judge_model: Mapped[str] = mapped_column(String(120))
    client_score_total: Mapped[int] = mapped_column(Integer, default=0)
    client_criteria: Mapped[dict[str, Any]] = mapped_column(JSONB)
    client_failure_tags: Mapped[list[str]] = mapped_column(JSONB, default=list)
    client_reasoning: Mapped[str] = mapped_column(Text)

    e2e_success: Mapped[bool] = mapped_column(Boolean, default=False)
    caixa_completa: Mapped[dict[str, Any]] = mapped_column(JSONB)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_agora_utc)


class EvalMultiTurnResultDB(Base):
    __tablename__ = "eval_multiturn_results"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    experiment_id: Mapped[str] = mapped_column(String(80), index=True)
    models_config: Mapped[dict[str, Any]] = mapped_column(JSONB)
    scenario_id: Mapped[str] = mapped_column(String(64), index=True)
    categoria_principal: Mapped[str] = mapped_column(String(32))
    run_index: Mapped[int] = mapped_column(Integer, default=1)
    session_id: Mapped[str] = mapped_column(String(80))
    total_turnos: Mapped[int] = mapped_column(Integer, default=0)

    expected_escalation: Mapped[bool] = mapped_column(Boolean, default=False)
    final_escalated: Mapped[bool] = mapped_column(Boolean, default=False)
    escalation_match: Mapped[bool] = mapped_column(Boolean, default=False)

    cache_hits: Mapped[int] = mapped_column(Integer, default=0)
    rag_skips: Mapped[int] = mapped_column(Integer, default=0)
    jargao_detectado: Mapped[bool] = mapped_column(Boolean, default=False)
    saudacao_repetida: Mapped[bool] = mapped_column(Boolean, default=False)
    latencia_media_turno_s: Mapped[float] = mapped_column(Float, default=0.0)
    latencia_total_s: Mapped[float] = mapped_column(Float, default=0.0)

    judge_model: Mapped[str] = mapped_column(String(120))
    judge_score_total: Mapped[int] = mapped_column(Integer, default=0)
    judge_criteria: Mapped[dict[str, Any]] = mapped_column(JSONB)
    judge_failure_tags: Mapped[list[str]] = mapped_column(JSONB, default=list)
    judge_reasoning: Mapped[str] = mapped_column(Text)

    client_judge_model: Mapped[str] = mapped_column(String(120))
    client_score_total: Mapped[int] = mapped_column(Integer, default=0)
    client_criteria: Mapped[dict[str, Any]] = mapped_column(JSONB)
    client_failure_tags: Mapped[list[str]] = mapped_column(JSONB, default=list)
    client_reasoning: Mapped[str] = mapped_column(Text)

    e2e_success: Mapped[bool] = mapped_column(Boolean, default=False)
    transcricao: Mapped[str] = mapped_column(Text)
    handoff_summary: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    turnos_detalhe: Mapped[list[dict[str, Any]]] = mapped_column(JSONB)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_agora_utc)


def criar_tabelas_eval() -> None:
    Base.metadata.create_all(bind=engine)