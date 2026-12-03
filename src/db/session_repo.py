from datetime import datetime, timezone
from typing import Any, Optional
from uuid import uuid4
from sqlalchemy import delete, func, select

from src.agents.schemas import (
    ConfirmacaoHumanaSchema,
    ResultadoConfirmacaoSchema,
    SugestaoCopilotoSchema,
)
from src.db.connection import SessionLocal
from src.db.models import ChatMessageDB, ChatSessionDB, CopilotTraceabilityDB

MAX_CHARS_TOPICO = 2400


class SessionRepository:
    def __init__(self, session_factory=SessionLocal, max_chars_topico: int = MAX_CHARS_TOPICO):
        self._session_factory = session_factory
        self.max_chars_topico = max_chars_topico

    @staticmethod
    def _parse_iso_datetime(valor: Optional[str]) -> Optional[datetime]:
        if not valor:
            return None
        try:
            return datetime.fromisoformat(valor)
        except ValueError:
            return None

    def obter_ou_criar_sessao(
        self,
        session_id: str,
        tenant_id: str = "default",
        customer_name: Optional[str] = None,
        customer_external_id: Optional[str] = None,
    ) -> ChatSessionDB:
        with self._session_factory() as db:
            stmt = select(ChatSessionDB).where(
                ChatSessionDB.session_id == session_id,
                ChatSessionDB.tenant_id == tenant_id,
            )
            sessao = db.execute(stmt).scalar_one_or_none()
            if sessao is None:
                if not customer_external_id:
                    total = db.execute(
                        select(func.count(ChatSessionDB.session_id)).where(
                            ChatSessionDB.tenant_id == tenant_id
                        )
                    ).scalar_one()
                    customer_external_id = f"cli-{total + 1:03d}"

                sessao = ChatSessionDB(
                    session_id=session_id,
                    tenant_id=tenant_id,
                    customer_name=customer_name,
                    customer_external_id=customer_external_id,
                )
                db.add(sessao)
                db.commit()
                db.refresh(sessao)
            db.expunge(sessao)
            return sessao

    def adicionar_mensagem_pendente(
        self,
        session_id: str,
        tenant_id: str,
        message_id: str,
        content: str,
        created_at: str,
    ) -> list[dict[str, Any]]:
        with self._session_factory() as db:
            sessao = db.execute(
                select(ChatSessionDB).where(
                    ChatSessionDB.session_id == session_id,
                    ChatSessionDB.tenant_id == tenant_id,
                )
            ).scalar_one_or_none()
            if not sessao:
                raise ValueError("Sessão não encontrada.")

            pendentes = list(sessao.pending_client_messages or [])
            pendentes.append(
                {
                    "message_id": message_id,
                    "content": content,
                    "created_at": created_at,
                }
            )
            sessao.pending_client_messages = pendentes
            db.commit()
            return pendentes

    def obter_mensagens_pendentes(
        self,
        session_id: str,
        tenant_id: str = "default",
    ) -> list[dict[str, Any]]:
        with self._session_factory() as db:
            sessao = db.execute(
                select(ChatSessionDB).where(
                    ChatSessionDB.session_id == session_id,
                    ChatSessionDB.tenant_id == tenant_id,
                )
            ).scalar_one_or_none()
            if not sessao:
                return []
            return list(sessao.pending_client_messages or [])

    def obter_historico_recente(
        self,
        session_id: str,
        tenant_id: str = "default",
        limite_mensagens: int = 4,
    ) -> str:
        with self._session_factory() as db:
            stmt = (
                select(ChatMessageDB)
                .where(
                    ChatMessageDB.session_id == session_id,
                    ChatMessageDB.tenant_id == tenant_id,
                )
                .order_by(ChatMessageDB.created_at.desc(), ChatMessageDB.message_id.desc())
                .limit(limite_mensagens)
            )
            mensagens = list(reversed(db.execute(stmt).scalars().all()))
            return self._formatar_mensagens(mensagens)

    def obter_transcricao_completa(self, session_id: str, tenant_id: str = "default") -> str:
        with self._session_factory() as db:
            stmt = (
                select(ChatMessageDB)
                .where(
                    ChatMessageDB.session_id == session_id,
                    ChatMessageDB.tenant_id == tenant_id,
                )
                .order_by(ChatMessageDB.turn_number.asc(), ChatMessageDB.created_at.asc())
            )
            mensagens = db.execute(stmt).scalars().all()
            return self._formatar_mensagens(mensagens)

    def obter_contexto_topico(
        self,
        session_id: str,
        categoria: str,
        tenant_id: str = "default",
    ) -> dict[str, Any]:
        with self._session_factory() as db:
            sessao = db.execute(
                select(ChatSessionDB).where(
                    ChatSessionDB.session_id == session_id,
                    ChatSessionDB.tenant_id == tenant_id,
                )
            ).scalar_one_or_none()

            ctx_salvo = (sessao.topic_contexts or {}).get(categoria, {}) if sessao else {}
            resumo_anterior = ctx_salvo.get("summary", "")
            resumido_ate = int(ctx_salvo.get("summarized_until_turn", 0))
            cached_chunks = ctx_salvo.get("cached_chunks", [])

            stmt = (
                select(ChatMessageDB)
                .where(
                    ChatMessageDB.session_id == session_id,
                    ChatMessageDB.tenant_id == tenant_id,
                    ChatMessageDB.topic_category == categoria,
                    ChatMessageDB.turn_number > resumido_ate,
                )
                .order_by(ChatMessageDB.turn_number.asc(), ChatMessageDB.created_at.asc())
            )
            mensagens_novas = db.execute(stmt).scalars().all()
            texto_novo = self._formatar_mensagens(mensagens_novas)

            partes = []
            if resumo_anterior:
                partes.append(f"[RESUMO ANTERIOR DO TÓPICO ({categoria})]: {resumo_anterior}")
            if texto_novo:
                partes.append(texto_novo)

            historico_formatado = "\n".join(partes)
            ultimo_turno = mensagens_novas[-1].turn_number if mensagens_novas else resumido_ate
            precisa_compactar = len(texto_novo) > self.max_chars_topico

            return {
                "historico_formatado": historico_formatado,
                "cached_chunks": cached_chunks,
                "resumo_anterior": resumo_anterior,
                "texto_novo": texto_novo,
                "ultimo_turno_topico": ultimo_turno,
                "precisa_compactar": precisa_compactar,
            }

    def salvar_sugestao_pendente(self, sugestao: SugestaoCopilotoSchema) -> None:
        caixa = sugestao.caixa_rastreabilidade
        with self._session_factory() as db:
            sessao = db.execute(
                select(ChatSessionDB).where(
                    ChatSessionDB.session_id == sugestao.session_id,
                    ChatSessionDB.tenant_id == sugestao.tenant_id,
                )
            ).scalar_one_or_none()
            if sessao is None:
                sessao = ChatSessionDB(
                    session_id=sugestao.session_id,
                    tenant_id=sugestao.tenant_id,
                    turno_global=0,
                    turnos_no_topico_atual=0,
                )
                db.add(sessao)
                db.flush()

            sessao.pending_suggestion = sugestao.model_dump()
            sessao.status = "AGUARDANDO_N1"

            trace = CopilotTraceabilityDB(
                suggestion_id=sugestao.suggestion_id,
                session_id=sugestao.session_id,
                tenant_id=sugestao.tenant_id,
                turn_number=(sessao.turno_global or 0) + 1,
                ai_suggested_text=sugestao.mensagem_sugerida,
                category=caixa.triagem_inicial.category,
                chunk_id=caixa.rag_contexto.chunk_id,
                reutilizado_do_cache=caixa.rag_contexto.reutilizado_do_cache,
                aprovado_auditor=caixa.auditoria.aprovado_para_envio,
                redator_alucinou=caixa.auditoria.redator_alucinou,
                requer_escalonamento=caixa.auditoria.requer_escalonamento,
                total_pipeline_s=caixa.telemetria_tempos_s.get("total_pipeline_s", 0.0),
                caixa_completa=caixa.model_dump(),
            )
            db.add(trace)
            db.commit()

    def obter_sugestao_pendente(
        self, session_id: str, suggestion_id: str, tenant_id: str = "default"
    ) -> SugestaoCopilotoSchema:
        with self._session_factory() as db:
            sessao = db.execute(
                select(ChatSessionDB).where(
                    ChatSessionDB.session_id == session_id,
                    ChatSessionDB.tenant_id == tenant_id,
                )
            ).scalar_one_or_none()
            if not sessao or not sessao.pending_suggestion:
                raise KeyError(f"Nenhuma sugestão pendente na sessão '{session_id}'.")
            if sessao.pending_suggestion.get("suggestion_id") != suggestion_id:
                raise KeyError(f"Sugestão '{suggestion_id}' não corresponde à pendente.")
            return SugestaoCopilotoSchema(**sessao.pending_suggestion)

    def confirmar_turno(
        self,
        sugestao: SugestaoCopilotoSchema,
        confirmacao: ConfirmacaoHumanaSchema,
        resultado: ResultadoConfirmacaoSchema,
    ) -> Optional[str]:
        """Efetiva mensagens, atualiza cache/trace e retorna categoria anterior se houve troca."""
        caixa = sugestao.caixa_rastreabilidade
        categoria = caixa.triagem_inicial.category
        chunk_id = caixa.rag_contexto.chunk_id
        is_followup = caixa.triagem_inicial.is_followup
        agora = datetime.now(timezone.utc)

        with self._session_factory() as db:
            sessao = db.execute(
                select(ChatSessionDB).where(
                    ChatSessionDB.session_id == sugestao.session_id,
                    ChatSessionDB.tenant_id == sugestao.tenant_id,
                )
            ).scalar_one()

            categoria_anterior = sessao.categoria_atual
            trocou_topico = bool(categoria_anterior and categoria_anterior != categoria)

            sessao.turno_global += 1
            turno_atual = sessao.turno_global
            if is_followup and sessao.categoria_atual == categoria:
                sessao.turnos_no_topico_atual += 1
            else:
                sessao.turnos_no_topico_atual = 1

            pendentes = list(sessao.pending_client_messages or [])

            sessao.categoria_atual = categoria
            sessao.chunks_em_cache = sugestao.chunks_usados
            sessao.pending_suggestion = None
            sessao.pending_client_messages = None
            sessao.status = resultado.status_sessao

            # Reatribui dict para o SQLAlchemy detectar mutação no JSONB
            contexts = dict(sessao.topic_contexts or {})
            ctx_cat = dict(contexts.get(categoria, {}))
            if sugestao.chunks_usados:
                ctx_cat["cached_chunks"] = sugestao.chunks_usados
            contexts[categoria] = ctx_cat
            sessao.topic_contexts = contexts

            if resultado.status_sessao == "ESCALADA_N2":
                sessao.escalated_at = agora
                sessao.handoff_summary = resultado.handoff_summary

            novas_msgs: list[ChatMessageDB] = []
            if pendentes:
                for p in pendentes:
                    msg_kwargs: dict[str, Any] = {
                        "message_id": p.get("message_id") or f"MSG-{uuid4().hex[:12]}",
                        "session_id": sugestao.session_id,
                        "tenant_id": sugestao.tenant_id,
                        "turn_number": turno_atual,
                        "sender_role": "CLIENT",
                        "topic_category": categoria,
                        "chunk_id": chunk_id,
                        "content": p["content"],
                    }
                    criado_em = self._parse_iso_datetime(p.get("created_at"))
                    if criado_em:
                        msg_kwargs["created_at"] = criado_em
                    novas_msgs.append(ChatMessageDB(**msg_kwargs))
            else:
                novas_msgs.append(
                    ChatMessageDB(
                        message_id=f"MSG-{uuid4().hex[:12]}",
                        session_id=sugestao.session_id,
                        tenant_id=sugestao.tenant_id,
                        turn_number=turno_atual,
                        sender_role="CLIENT",
                        topic_category=categoria,
                        chunk_id=chunk_id,
                        content=sugestao.pergunta_cliente,
                    )
                )

            novas_msgs.append(
                ChatMessageDB(
                    message_id=f"MSG-{uuid4().hex[:12]}",
                    session_id=sugestao.session_id,
                    tenant_id=sugestao.tenant_id,
                    turn_number=turno_atual,
                    sender_role="HUMAN_N1",
                    topic_category=categoria,
                    chunk_id=chunk_id,
                    content=resultado.mensagem_final_enviada,
                    created_at=agora,
                )
            )
            db.add_all(novas_msgs)

            trace = db.execute(
                select(CopilotTraceabilityDB).where(
                    CopilotTraceabilityDB.suggestion_id == confirmacao.suggestion_id,
                    CopilotTraceabilityDB.tenant_id == sugestao.tenant_id,
                )
            ).scalar_one_or_none()
            if trace:
                trace.human_final_text = resultado.mensagem_final_enviada
                trace.human_action = confirmacao.acao_humana
                trace.atendente_id = confirmacao.atendente_id
                trace.was_edited = resultado.was_edited
                trace.edit_ratio = resultado.edit_ratio
                trace.confirmed_at = agora

            db.commit()
            return categoria_anterior if trocou_topico else None

    def escalar_sessao_livre(
        self,
        session_id: str,
        tenant_id: str,
        attendant_id: str,
        mensagem_aviso: str,
        handoff_summary: str,
    ) -> dict[str, Any]:
        """Escala a sessão para N2/N3 a qualquer momento, efetivando pendentes e aviso do N1."""
        agora = datetime.now(timezone.utc)
        with self._session_factory() as db:
            sessao = db.execute(
                select(ChatSessionDB).where(
                    ChatSessionDB.session_id == session_id,
                    ChatSessionDB.tenant_id == tenant_id,
                )
            ).scalar_one_or_none()
            if not sessao:
                raise ValueError("Sessão não encontrada.")

            pendentes = list(sessao.pending_client_messages or [])
            pending_sug = sessao.pending_suggestion or {}

            sessao.turno_global = (sessao.turno_global or 0) + 1
            turno_atual = sessao.turno_global

            categoria = sessao.categoria_atual
            chunk_id = None
            if pending_sug:
                caixa = pending_sug.get("caixa_rastreabilidade") or {}
                categoria = (caixa.get("triagem_inicial") or {}).get("category") or categoria
                chunk_id = (caixa.get("rag_contexto") or {}).get("chunk_id")
                if categoria:
                    sessao.categoria_atual = categoria

            novas_msgs: list[ChatMessageDB] = []
            for p in pendentes:
                msg_kwargs: dict[str, Any] = {
                    "message_id": p.get("message_id") or f"MSG-{uuid4().hex[:12]}",
                    "session_id": session_id,
                    "tenant_id": tenant_id,
                    "turn_number": turno_atual,
                    "sender_role": "CLIENT",
                    "topic_category": categoria,
                    "chunk_id": chunk_id,
                    "content": p["content"],
                }
                criado_em = self._parse_iso_datetime(p.get("created_at"))
                if criado_em:
                    msg_kwargs["created_at"] = criado_em
                novas_msgs.append(ChatMessageDB(**msg_kwargs))

            msg_n1_id = f"MSG-{uuid4().hex[:12]}"
            if mensagem_aviso:
                novas_msgs.append(
                    ChatMessageDB(
                        message_id=msg_n1_id,
                        session_id=session_id,
                        tenant_id=tenant_id,
                        turn_number=turno_atual,
                        sender_role="HUMAN_N1",
                        topic_category=categoria,
                        chunk_id=chunk_id,
                        content=mensagem_aviso,
                        created_at=agora,
                    )
                )

            if novas_msgs:
                db.add_all(novas_msgs)

            suggestion_id = pending_sug.get("suggestion_id")
            if suggestion_id:
                trace = db.execute(
                    select(CopilotTraceabilityDB).where(
                        CopilotTraceabilityDB.suggestion_id == suggestion_id,
                        CopilotTraceabilityDB.tenant_id == tenant_id,
                    )
                ).scalar_one_or_none()
                if trace:
                    trace.human_final_text = mensagem_aviso
                    trace.human_action = "ESCALADA_N2"
                    trace.atendente_id = attendant_id
                    trace.confirmed_at = agora

            sessao.pending_suggestion = None
            sessao.pending_client_messages = None
            sessao.status = "ESCALADA_N2"
            sessao.escalated_at = agora
            sessao.handoff_summary = handoff_summary
            db.commit()

            return {
                "message_id": msg_n1_id if mensagem_aviso else None,
                "categoria_atual": sessao.categoria_atual,
                "escalated_at": agora.isoformat(),
            }

    def atualizar_resumo_topico(
        self,
        session_id: str,
        categoria: str,
        resumo: str,
        ate_turno: int,
        tenant_id: str = "default",
    ) -> None:
        with self._session_factory() as db:
            sessao = db.execute(
                select(ChatSessionDB).where(
                    ChatSessionDB.session_id == session_id,
                    ChatSessionDB.tenant_id == tenant_id,
                )
            ).scalar_one_or_none()
            if not sessao or sessao.status == "ENCERRADA":
                return

            contexts = dict(sessao.topic_contexts or {})
            ctx_cat = dict(contexts.get(categoria, {}))
            ctx_cat["summary"] = resumo
            ctx_cat["summarized_until_turn"] = ate_turno
            contexts[categoria] = ctx_cat
            sessao.topic_contexts = contexts
            db.commit()

    def encerrar_sessao(self, session_id: str, tenant_id: str = "default") -> None:
        """Encerra sessão e limpa estado temporário preservando histórico e auditoria."""
        with self._session_factory() as db:
            sessao = db.execute(
                select(ChatSessionDB).where(
                    ChatSessionDB.session_id == session_id,
                    ChatSessionDB.tenant_id == tenant_id,
                )
            ).scalar_one_or_none()
            if not sessao:
                return

            sessao.status = "ENCERRADA"
            sessao.closed_at = datetime.now(timezone.utc)
            sessao.chunks_em_cache = None
            sessao.topic_contexts = None
            sessao.pending_suggestion = None
            sessao.pending_client_messages = None
            db.commit()

    def limpar_sessao_teste(self, session_id: str) -> None:
        with self._session_factory() as db:
            db.execute(delete(CopilotTraceabilityDB).where(CopilotTraceabilityDB.session_id == session_id))
            db.execute(delete(ChatMessageDB).where(ChatMessageDB.session_id == session_id))
            db.execute(delete(ChatSessionDB).where(ChatSessionDB.session_id == session_id))
            db.commit()

    @staticmethod
    def _formatar_mensagens(mensagens: list[ChatMessageDB]) -> str:
        linhas = []
        for m in mensagens:
            autor = "CLIENTE" if m.sender_role == "CLIENT" else "ATENDENTE N1"
            linhas.append(f"{autor}: {m.content}")
        return "\n".join(linhas)

    @staticmethod
    def _extrair_motivo_auditoria(trace: Optional[CopilotTraceabilityDB]) -> Optional[str]:
        if not trace or not isinstance(trace.caixa_completa, dict):
            return None
        auditoria = trace.caixa_completa.get("auditoria") or {}
        return auditoria.get("analise_raciocinio") or auditoria.get("feedback_correcao")

    def listar_sessoes(
        self,
        tenant_id: str = "default",
        status: Optional[str] = None,
        limite: int = 50,
    ) -> list[dict[str, Any]]:
        with self._session_factory() as db:
            stmt = select(ChatSessionDB).where(ChatSessionDB.tenant_id == tenant_id)
            if status:
                stmt = stmt.where(ChatSessionDB.status == status)
            stmt = stmt.order_by(ChatSessionDB.updated_at.desc()).limit(limite)

            sessoes = db.execute(stmt).scalars().all()
            return [self._serializar_sessao(s) for s in sessoes]

    def listar_fila_especialista(
        self,
        tenant_id: str = "default",
        limite: int = 50,
    ) -> list[dict[str, Any]]:
        with self._session_factory() as db:
            stmt = (
                select(ChatSessionDB)
                .where(
                    ChatSessionDB.tenant_id == tenant_id,
                    ChatSessionDB.status == "ESCALADA_N2",
                )
                .order_by(ChatSessionDB.escalated_at.desc(), ChatSessionDB.updated_at.desc())
                .limit(limite)
            )
            sessoes = db.execute(stmt).scalars().all()
            return [self._serializar_sessao(s) for s in sessoes]

    def listar_mensagens_sessao(
        self,
        session_id: str,
        tenant_id: str = "default",
    ) -> list[dict[str, Any]]:
        with self._session_factory() as db:
            stmt = (
                select(ChatMessageDB)
                .where(
                    ChatMessageDB.session_id == session_id,
                    ChatMessageDB.tenant_id == tenant_id,
                )
                .order_by(ChatMessageDB.turn_number.asc(), ChatMessageDB.created_at.asc())
            )
            mensagens = db.execute(stmt).scalars().all()
            return [
                {
                    "message_id": m.message_id,
                    "turn_number": m.turn_number,
                    "sender_role": m.sender_role,
                    "topic_category": m.topic_category,
                    "chunk_id": m.chunk_id,
                    "content": m.content,
                    "created_at": m.created_at.isoformat() if m.created_at else None,
                }
                for m in mensagens
            ]

    def obter_detalhe_sessao(
        self,
        session_id: str,
        tenant_id: str = "default",
    ) -> Optional[dict[str, Any]]:
        with self._session_factory() as db:
            sessao = db.execute(
                select(ChatSessionDB).where(
                    ChatSessionDB.session_id == session_id,
                    ChatSessionDB.tenant_id == tenant_id,
                )
            ).scalar_one_or_none()
            if not sessao:
                return None

            trace_escalada = db.execute(
                select(CopilotTraceabilityDB)
                .where(
                    CopilotTraceabilityDB.session_id == session_id,
                    CopilotTraceabilityDB.tenant_id == tenant_id,
                    CopilotTraceabilityDB.requer_escalonamento.is_(True),
                )
                .order_by(CopilotTraceabilityDB.created_at.desc())
                .limit(1)
            ).scalar_one_or_none()

            if trace_escalada is None and sessao.status == "ESCALADA_N2":
                trace_escalada = db.execute(
                    select(CopilotTraceabilityDB)
                    .where(
                        CopilotTraceabilityDB.session_id == session_id,
                        CopilotTraceabilityDB.tenant_id == tenant_id,
                    )
                    .order_by(CopilotTraceabilityDB.created_at.desc())
                    .limit(1)
                ).scalar_one_or_none()

            dados = self._serializar_sessao(sessao)
            dados["pending_suggestion"] = sessao.pending_suggestion
            dados["pending_client_messages"] = list(sessao.pending_client_messages or [])
            dados["auditor_escalation_reason"] = self._extrair_motivo_auditoria(trace_escalada)
            dados["mensagens"] = self.listar_mensagens_sessao(session_id, tenant_id=tenant_id)
            return dados

    def registrar_mensagem_direta(
        self,
        session_id: str,
        tenant_id: str,
        sender_role: str,
        content: str,
    ) -> dict[str, Any]:
        with self._session_factory() as db:
            sessao = db.execute(
                select(ChatSessionDB).where(
                    ChatSessionDB.session_id == session_id,
                    ChatSessionDB.tenant_id == tenant_id,
                )
            ).scalar_one_or_none()
            if sessao is None:
                raise ValueError("Sessão não encontrada.")

            sessao.turno_global = (sessao.turno_global or 0) + 1
            msg = ChatMessageDB(
                message_id=f"MSG-{uuid4().hex[:12]}",
                session_id=session_id,
                tenant_id=tenant_id,
                turn_number=sessao.turno_global,
                sender_role=sender_role,
                topic_category=sessao.categoria_atual,
                content=content,
            )
            db.add(msg)
            db.commit()
            db.refresh(msg)
            return {
                "message_id": msg.message_id,
                "turn_number": msg.turn_number,
                "sender_role": msg.sender_role,
                "content": msg.content,
                "created_at": msg.created_at.isoformat() if msg.created_at else None,
            }

    @staticmethod
    def _serializar_sessao(s: ChatSessionDB) -> dict[str, Any]:
        return {
            "session_id": s.session_id,
            "tenant_id": s.tenant_id,
            "customer_name": s.customer_name,
            "customer_external_id": s.customer_external_id,
            "status": s.status,
            "turno_global": s.turno_global,
            "turnos_no_topico_atual": s.turnos_no_topico_atual,
            "categoria_atual": s.categoria_atual,
            "handoff_summary": s.handoff_summary,
            "tem_sugestao_pendente": bool(s.pending_suggestion),
            "created_at": s.created_at.isoformat() if s.created_at else None,
            "updated_at": s.updated_at.isoformat() if s.updated_at else None,
            "escalated_at": s.escalated_at.isoformat() if s.escalated_at else None,
            "closed_at": s.closed_at.isoformat() if s.closed_at else None,
        }