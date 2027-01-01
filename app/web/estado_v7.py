"""
Extensão v7.0 da fachada EstadoWeb — Catálogo, Minha Matrícula, Operações
Acadêmicas, Planejamento, Calendário e Desempenho/Benchmarks.

Mantém `app/web/estado.py` enxuto e coeso, expondo todas as novas ações com as
mesmas regras de validação, segurança, 409 `precisa_confirmar` e auditoria.
"""
from __future__ import annotations

import asyncio
import threading
import time
from typing import Any, Dict, List, Optional, Tuple

from app.core import benchmarks as bench_mod
from app.core import calendario as cal_mod
from app.core import catalogo as cat_mod
from app.core import minha_matricula as mat_mod
from app.core import operacoes_academicas as ops_mod
from app.core import planejador as plan_mod
from app.core.config import Disciplina, salvar_disciplinas, salvar_settings
from app.core.resource_monitor import obter_monitor_recursos


def _bool(valor: Any) -> bool:
    return valor is True or (isinstance(valor, str) and valor.lower() in ("1", "true", "sim", "on"))


def _inteiro(valor: Any, padrao: Any = 0) -> Any:
    try:
        return int(valor)
    except (TypeError, ValueError, OverflowError):
        return padrao


def _itens(valor: Any) -> List[Any]:
    """A lista recebida, ou o texto separado por vírgula; qualquer outro tipo vira lista vazia."""
    if isinstance(valor, str):
        return [v.strip() for v in valor.replace(";", ",").replace("\n", ",").split(",") if v.strip()]
    return valor if isinstance(valor, list) else []


class EstadoV7Mixin:
    """Mixin herdado por `EstadoWeb` com os recursos da v7.0.0."""

    def _init_v7(self) -> None:
        self._lock_v7 = threading.RLock()
        self._monitor_recursos = obter_monitor_recursos()
        self._cat_thread: Optional[threading.Thread] = None
        self._cat_stop = threading.Event()
        self._cat_progresso: Dict[str, Any] = {"em_execucao": False, "atual": 0, "total": 0, "etapa": "parado"}
        self._bench_thread: Optional[threading.Thread] = None
        self._bench_stop = threading.Event()
        self._bench_progresso: Dict[str, Any] = {"em_execucao": False, "atual": 0, "total": 0, "etapa": "parado", "ultimo": None}
        # Segurança transacional (seção 9.4): operações interrompidas em crash nunca são reenviadas.
        try:
            ops_mod.reconciliar_apos_reinicio()
        except Exception:
            pass

    def _encerrar_v7(self) -> None:
        """Cancela atualizações do catálogo e benchmarks ativos ao encerrar a Interface Web."""
        self._cat_stop.set()
        self._bench_stop.set()
        for th in (self._cat_thread, self._bench_thread):
            if th and th.is_alive():
                try:
                    th.join(timeout=2.0)
                except Exception:
                    pass

    def _conta_hash_atual(self) -> str:
        usuario = getattr(getattr(self, "sessao", None), "sigaa", None)
        return mat_mod.hash_conta(getattr(usuario, "usuario", "") or "")

    # ── Catálogo Acadêmico ────────────────────────────────────────────────

    def catalogo_status(self) -> Dict[str, Any]:
        ttl = float((self.settings.get("catalogo") or {}).get("ttl_horas") or 24)
        with self._lock_v7:
            prog = dict(self._cat_progresso)
        return {"status": cat_mod.status_catalogo(ttl_horas=ttl), "atualizacao": prog}

    def catalogo_buscar(self, query: Dict[str, List[str]]) -> Dict[str, Any]:
        def q1(k: str, padrao: str = "") -> str:
            return (query.get(k) or [padrao])[0]

        dep_raw = q1("departamento_id")
        dep_id = _inteiro(dep_raw, None)
        ttl = float((self.settings.get("catalogo") or {}).get("ttl_horas") or 24)
        res = cat_mod.buscar_catalogo(
            q=q1("q"),
            codigo=q1("codigo"),
            departamento_id=dep_id,
            curso=q1("curso"),
            professor=q1("professor"),
            turma=q1("turma"),
            periodo=q1("periodo"),
            turno=q1("turno"),
            campus=q1("campus"),
            local=q1("local"),
            apenas_com_vagas=q1("com_vagas") in ("1", "true", "sim"),
            ordenar_por=q1("ordenar_por", "codigo"),
            ordem=q1("ordem", "asc"),
            limite=_inteiro(q1("limite"), 100),
            offset=_inteiro(q1("offset")),
            ttl_horas=ttl,
        )
        with self._lock_v7:
            res["atualizacao"] = dict(self._cat_progresso)
        return res

    def catalogo_popular_demo(self, dados: Dict[str, Any]) -> Dict[str, Any]:
        periodo = str(dados.get("periodo") or "").strip() or None
        return cat_mod.popular_catalogo_demo(periodo=periodo)

    def catalogo_limpar_demo(self) -> Dict[str, Any]:
        removidas = cat_mod.limpar_demo_catalogo()
        return {"ok": True, "removidas": removidas, "status": cat_mod.status_catalogo()}

    def catalogo_atualizar_iniciar(self, dados: Dict[str, Any]) -> Dict[str, Any]:
        from app.web.estado import ErroApi
        with self._lock_v7:
            if self._cat_thread and self._cat_thread.is_alive():
                raise ErroApi(409, "Já existe uma atualização do catálogo em andamento.")
            deptos = [n for n in (_inteiro(x) for x in _itens(dados.get("departamentos_ids") or dados.get("departamentos"))) if n > 0]
            if not deptos:
                # Se não informou, atualiza os departamentos das disciplinas já cadastradas (ou principais da UnB)
                deptos = sorted({d.departamento for d in self.disciplinas if d.departamento > 0}) or [508, 518, 673]
            ano = _inteiro(dados.get("ano"), None)
            periodo = _inteiro(dados.get("periodo"), None)

            self._cat_stop.clear()
            self._cat_progresso = {
                "em_execucao": True, "atual": 0, "total": len(deptos),
                "etapa": "iniciando", "turmas_salvas": 0, "erros": 0, "resultado": None,
            }

            def _rodar():
                def on_prog(p: Dict[str, Any]) -> None:
                    with self._lock_v7:
                        self._cat_progresso.update(p)
                        self._cat_progresso["em_execucao"] = True

                try:
                    res = asyncio.run(cat_mod.atualizar_catalogo_sigaa(
                        deptos, ano=ano, periodo=periodo,
                        on_progresso=on_prog, stop_event=self._cat_stop,
                    ))
                    with self._lock_v7:
                        self._cat_progresso.update({
                            "em_execucao": False, "etapa": "cancelado" if res.get("cancelado") else "concluido",
                            "turmas_salvas": res.get("turmas_salvas", 0), "erros": len(res.get("erros") or []),
                            "resultado": res,
                        })
                except Exception as e:
                    with self._lock_v7:
                        self._cat_progresso.update({"em_execucao": False, "etapa": "erro", "erro": str(e)})

            self._cat_thread = threading.Thread(target=_rodar, name="AtualizaCatalogo", daemon=True)
            self._cat_thread.start()
        return {"ok": True, "mensagem": f"Atualização controlada iniciada para {len(deptos)} departamento(s).", "atualizacao": dict(self._cat_progresso)}

    def catalogo_atualizar_cancelar(self) -> Dict[str, Any]:
        self._cat_stop.set()
        return {"ok": True, "mensagem": "Cancelamento solicitado; os dados já salvos serão preservados."}

    def catalogo_adicionar_monitoramento(self, dados: Dict[str, Any]) -> Dict[str, Any]:
        """Adiciona uma ou múltiplas turmas selecionadas no catálogo à lista de monitoramento."""
        from app.web.estado import ErroApi
        turmas = [t for t in _itens(dados.get("turmas")) if isinstance(t, dict)]
        if not turmas:
            raise ErroApi(400, "Selecione ao menos uma turma do catálogo.")
        grupo_auto = _bool(dados.get("agrupar_por_disciplina", True))
        adicionadas = []
        ignoradas = []
        with self.lock:
            existentes = {d.chave() for d in self.disciplinas}
            cont_cod: Dict[str, int] = {}
            for t in turmas:
                cod = str(t.get("codigo") or "").strip().upper()
                cont_cod[cod] = cont_cod.get(cod, 0) + 1
            for t in turmas:
                cod = str(t.get("codigo") or "").strip().upper()
                tur = str(t.get("turma") or "").strip()
                if tur.isdecimal() and len(tur) == 1:
                    tur = tur.zfill(2)
                dep = _inteiro(t.get("departamento_id") or t.get("departamento"))
                if not cod or not tur or dep <= 0:
                    ignoradas.append(f"{cod}-{tur}: dados incompletos")
                    continue
                chave = f"{cod}-{tur}"
                if chave in existentes:
                    ignoradas.append(f"{chave}: já cadastrada")
                    continue
                grupo = str(t.get("grupo") or (cod.lower() if (grupo_auto and cont_cod.get(cod, 0) > 1) else "")).strip()
                nova = Disciplina(
                    codigo=cod, turma=tur, departamento=dep, ativa=True,
                    professor=str(t.get("professor") or ""), grupo=grupo,
                    prioridade=str(t.get("prioridade") or "normal"),
                    nome=str(t.get("nome") or ""), horario=str(t.get("horario") or ""),
                    local=str(t.get("local") or ""), creditos=int(t.get("creditos") or 4),
                    periodo=str(t.get("periodo") or ""),
                )
                self.disciplinas.append(nova)
                existentes.add(chave)
                adicionadas.append(chave)
                if self._executor and self._executor.em_execucao() and hasattr(self._motor, "adicionar_alvo"):
                    self._executor.chamar(self._motor.adicionar_alvo, nova.como_alvo())
            if adicionadas:
                salvar_disciplinas(self.disciplinas)
        return {
            "ok": True,
            "adicionadas": adicionadas,
            "ignoradas": ignoradas,
            "mensagem": f"{len(adicionadas)} turma(s) adicionada(s) ao monitoramento.",
        }

    # ── Minha Matrícula ───────────────────────────────────────────────────

    def minha_matricula_visao(self) -> Dict[str, Any]:
        planos = plan_mod.carregar_planos()
        planejadas: List[Dict[str, Any]] = []
        if planos:
            for it in planos[0].get("itens") or []:
                cat = cat_mod.obter_turmas_por_codigo(it["codigo"], periodo=planos[0].get("periodo", ""))
                prim = cat[0] if cat else {}
                planejadas.append({
                    "codigo": it["codigo"],
                    "turma": (it.get("turmas_principais") or [prim.get("turma", "01")])[0],
                    "nome": it.get("nome") or prim.get("nome", it["codigo"]),
                    "horario": prim.get("horario", ""),
                    "local": prim.get("local", ""),
                    "professor": prim.get("professor", ""),
                })
        ops = ops_mod.listar_operacoes(limite=50, conta_hash=self._conta_hash_atual())
        with self.lock:
            mon = list(self.disciplinas)
        return mat_mod.visao_consolidada(
            disciplinas_monitoradas=mon,
            disciplinas_planejadas=planejadas,
            operacoes_academicas=ops,
            conta_hash_esperada=self._conta_hash_atual(),
        )

    def minha_matricula_limpar_demo(self) -> Dict[str, Any]:
        mat_mod.limpar_demo()
        return {"ok": True, "visao": self.minha_matricula_visao()}

    def minha_matricula_sincronizar(self, dados: Dict[str, Any]) -> Dict[str, Any]:
        from app.web.estado import ErroApi
        if _bool(dados.get("demo")):
            res = mat_mod.sincronizar_demo(periodo=str(dados.get("periodo") or "").strip() or None)
            return {**res, "visao": self.minha_matricula_visao()}
        cred = self.sessao.sigaa
        if not cred.usuario or not cred.senha:
            raise ErroApi(400, "Preencha matrícula e senha na aba Credenciais para sincronizar com o SIGAA (ou use 'Sincronizar Demo').")
        try:
            res = asyncio.run(mat_mod.sincronizar_com_sigaa(cred, urls=self.settings.get("urls")))
            return {**res, "visao": self.minha_matricula_visao()}
        except Exception as e:
            raise ErroApi(502, str(e))

    def minha_matricula_cumpridas(self, dados: Dict[str, Any]) -> Dict[str, Any]:
        codigos = [str(c).strip() for c in _itens(dados.get("cumpridas")) if str(c).strip()]
        snap = mat_mod.salvar_cumpridas(codigos)
        return {"ok": True, "cumpridas": snap["cumpridas"], "mensagem": f"{len(snap['cumpridas'])} disciplina(s) cumprida(s) registrada(s)."}

    # ── Operações Acadêmicas (Troca, Retirada, Trancamento) ──────────────

    def academico_listar(self) -> Dict[str, Any]:
        cfg_ac = self.settings.get("academico") or {}
        return {
            "operacoes": ops_mod.listar_operacoes(limite=100),
            "estados": dict(ops_mod.ESTADOS_OPERACAO),
            "trancamento_experimental_ativo": bool(cfg_ac.get("habilitar_trancamento_experimental", False)),
            "modo_simulacao_padrao": bool(cfg_ac.get("modo_simulacao_operacoes", True)),
        }

    def academico_preparar(self, dados: Dict[str, Any]) -> Dict[str, Any]:
        from app.web.estado import ErroApi
        cfg_ac = self.settings.get("academico") or {}
        try:
            op = ops_mod.preparar_operacao(
                tipo=str(dados.get("tipo") or ""),
                codigo_origem=str(dados.get("codigo_origem") or ""),
                turma_origem=str(dados.get("turma_origem") or ""),
                codigo_destino=str(dados.get("codigo_destino") or ""),
                turma_destino=str(dados.get("turma_destino") or ""),
                periodo=str(dados.get("periodo") or ""),
                dry_run=_bool(dados.get("dry_run", True)),
                habilitar_trancamento_experimental=bool(cfg_ac.get("habilitar_trancamento_experimental", False)),
                conta_hash=self._conta_hash_atual(),
                motivo=str(dados.get("motivo") or ""),
            )
            return {"ok": True, "operacao": op}
        except ValueError as e:
            raise ErroApi(400, str(e))

    def academico_executar(self, op_id: str, dados: Dict[str, Any]) -> Dict[str, Any]:
        from app.web.estado import ErroApi, _precisa_confirmar
        op = ops_mod.obter_operacao(op_id)
        if not op:
            raise ErroApi(404, "Operação acadêmica não encontrada.")
        if not _bool(dados.get("confirmado")):
            riscos_txt = "\n".join(f"• {r}" for r in op.get("riscos") or [])
            modo_txt = "SIMULAÇÃO (DRY RUN — nada será enviado ao SIGAA)" if op["dry_run"] else "OPERAÇÃO REAL NO SIGAA (IRREVERSÍVEL)"
            raise _precisa_confirmar(
                f"Confirmar {op['tipo'].upper()} de {op['codigo_origem']}-{op['turma_origem']}?\n\n"
                f"Modo: {modo_txt}\n\nRiscos e verificações:\n{riscos_txt}",
                titulo=f"Confirmar {op['tipo']}",
                operacao=op,
            )
        try:
            res = asyncio.run(ops_mod.executar_operacao(
                op_id,
                confirmado=True,
                credenciais=self.sessao.sigaa,
                urls=self.settings.get("urls"),
                confirmar_etapa_destino=_bool(dados.get("confirmar_etapa_destino", False)),
            ))
            return {"ok": True, "operacao": res}
        except ValueError as e:
            raise ErroApi(400, str(e))

    def academico_cancelar(self, op_id: str) -> Dict[str, Any]:
        from app.web.estado import ErroApi
        try:
            return {"ok": True, "operacao": ops_mod.cancelar_operacao(op_id)}
        except ValueError as e:
            raise ErroApi(400, str(e))

    def academico_reconciliar(self, op_id: str) -> Dict[str, Any]:
        from app.web.estado import ErroApi
        try:
            return {"ok": True, "operacao": ops_mod.reconciliar_operacao(op_id, conta_hash=self._conta_hash_atual())}
        except ValueError as e:
            raise ErroApi(400, str(e))

    # ── Planejamento Acadêmico ────────────────────────────────────────────

    def planejador_listar(self) -> Dict[str, Any]:
        return {
            "planos": plan_mod.carregar_planos(),
            "preferencias_padrao": dict(plan_mod.PREFERENCIAS_PADRAO),
            "semestres": cat_mod.semestres_referencia(),
        }

    def planejador_salvar(self, dados: Dict[str, Any]) -> Dict[str, Any]:
        from app.web.estado import ErroApi
        try:
            plano = plan_mod.salvar_plano(dados)
            return {"ok": True, "plano": plano}
        except ValueError as e:
            raise ErroApi(400, str(e))

    def planejador_remover(self, plano_id: str) -> Dict[str, Any]:
        from app.web.estado import ErroApi
        if not plan_mod.remover_plano(plano_id):
            raise ErroApi(404, "Plano não encontrado.")
        return {"ok": True}

    def planejador_duplicar(self, plano_id: str) -> Dict[str, Any]:
        from app.web.estado import ErroApi
        try:
            plano = plan_mod.duplicar_plano(plano_id)
            return {"ok": True, "plano": plano}
        except ValueError as e:
            raise ErroApi(400, str(e))

    def planejador_otimizar(self, dados: Dict[str, Any]) -> Dict[str, Any]:
        from app.web.estado import ErroApi
        plano_id = str(dados.get("plano_id") or "").strip()
        plano = plan_mod.obter_plano(plano_id) if plano_id else dados.get("plano")
        if not isinstance(plano, dict):
            raise ErroApi(400, "Informe um plano salvo ou os dados do plano para otimizar.")
        snap = mat_mod.carregar_snapshot()
        usar_grade_fixa = _bool(dados.get("considerar_minha_matricula", True))
        grade_fixa = snap["disciplinas"] if (usar_grade_fixa and snap.get("sincronizada")) else []
        res = plan_mod.otimizar_plano(
            plano,
            grade_fixa=grade_fixa,
            cumpridas=snap.get("cumpridas") or (),
            limite_solucoes=max(1, min(_inteiro(dados.get("limite"), 5), 10)),
        )
        return {"ok": True, **res}

    def planejador_aplicar_motor(self, dados: Dict[str, Any]) -> Dict[str, Any]:
        from app.web.estado import ErroApi, _precisa_confirmar
        plano_id = str(dados.get("plano_id") or "").strip()
        plano = plan_mod.obter_plano(plano_id)
        if not plano:
            raise ErroApi(404, "Plano não encontrado.")
        snap = mat_mod.carregar_snapshot()
        conv = plan_mod.converter_plano_para_motor(
            plano,
            solucao_escolhida=dados.get("solucao") if isinstance(dados.get("solucao"), dict) else None,
            matriculadas=snap.get("disciplinas") or (),
            incluir_alternativas=_bool(dados.get("incluir_alternativas", True)),
        )
        novas = conv["disciplinas"]
        if not novas:
            raise ErroApi(400, "Nenhuma disciplina nova para enviar ao motor.", avisos=conv["avisos"], ignoradas=conv["ignoradas_ja_matriculadas"])

        if not _bool(dados.get("confirmado")):
            resumo_itens = ", ".join(d.chave() for d in novas[:8]) + ("…" if len(novas) > 8 else "")
            raise _precisa_confirmar(
                f"Enviar {len(novas)} turma(s) do plano '{plano['nome']}' para o monitoramento ({resumo_itens})?\n\n"
                "Nenhuma execução será iniciada automaticamente — você mantém o modo Somente Monitoramento / DRY RUN.",
                titulo="Aplicar plano ao monitoramento",
                previa={
                    "quantidade": len(novas),
                    "turmas": [d.chave() for d in novas],
                    "ignoradas_ja_matriculadas": conv["ignoradas_ja_matriculadas"],
                    "avisos": conv["avisos"],
                },
            )

        adicionadas = []
        with self.lock:
            existentes = {d.chave() for d in self.disciplinas}
            for d in novas:
                if d.chave() not in existentes:
                    self.disciplinas.append(d)
                    existentes.add(d.chave())
                    adicionadas.append(d.chave())
            if adicionadas:
                salvar_disciplinas(self.disciplinas)
        return {
            "ok": True,
            "adicionadas": adicionadas,
            "ignoradas_ja_matriculadas": conv["ignoradas_ja_matriculadas"],
            "avisos": conv["avisos"],
            "mensagem": f"{len(adicionadas)} turma(s) adicionada(s) ao monitoramento a partir do plano '{plano['nome']}'.",
        }

    def planejador_importar(self, dados: Dict[str, Any]) -> Dict[str, Any]:
        from app.web.estado import ErroApi
        conteudo = str(dados.get("conteudo") or "")
        try:
            plano = plan_mod.importar_plano_json(conteudo)
            return {"ok": True, "plano": plano}
        except ValueError as e:
            raise ErroApi(400, str(e))

    def planejador_exportar(self, plano_id: str) -> Tuple[bytes, str]:
        from app.web.estado import ErroApi
        try:
            txt = plan_mod.exportar_plano_json(plano_id)
            return txt.encode("utf-8"), f"plano_{plano_id}.json"
        except ValueError as e:
            raise ErroApi(404, str(e))

    # ── Calendário Acadêmico ──────────────────────────────────────────────

    def calendario_resumo(self) -> Dict[str, Any]:
        return cal_mod.resumo_calendario()

    def calendario_atualizar_saa(self) -> Dict[str, Any]:
        from app.web.estado import ErroApi
        try:
            return cal_mod.atualizar_calendario_saa()
        except ValueError as e:
            raise ErroApi(502, str(e))

    def calendario_confirmar(self, dados: Dict[str, Any]) -> Dict[str, Any]:
        from app.web.estado import ErroApi
        periodo = str(dados.get("periodo") or "").strip()
        if not periodo:
            raise ErroApi(400, "Informe o semestre (ex: 2026.2).")
        try:
            res = cal_mod.confirmar_revisao_calendario(
                periodo, janelas=None if dados.get("janelas") is None else [j for j in _itens(dados["janelas"]) if isinstance(j, dict)])
            return {"ok": True, "calendario": res}
        except ValueError as e:
            raise ErroApi(400, str(e))

    def calendario_exportar_ics(self, periodo: str = "") -> Tuple[bytes, str]:
        conteudo = cal_mod.exportar_ics(periodo or None).encode("utf-8")
        nome = f"calendario_unb_{periodo or 'todos'}.ics"
        return conteudo, nome

    def grade_exportar_ics(self) -> Tuple[bytes, str]:
        from app.web.estado import ErroApi
        snap = self.minha_matricula_visao()["snapshot"]
        try:
            return cal_mod.exportar_grade_ics(snap["disciplinas"], snap.get("periodo")).encode("utf-8"), "grade_de_aulas.ics"
        except ValueError as e:
            raise ErroApi(400, str(e))

    # ── Desempenho em Tempo Real e Central de Benchmarks ──────────────────

    def desempenho_recursos(self) -> Dict[str, Any]:
        snap_motor = self._motor.snapshot() if (self._executor and self._executor.em_execucao() and self._motor) else None
        dados = self._monitor_recursos.amostrar(motor_snapshot=snap_motor)
        with self._lock_v7:
            dados["benchmark_em_execucao"] = bool(self._bench_progresso.get("em_execucao"))
        return dados

    def benchmarks_listar(self) -> Dict[str, Any]:
        with self._lock_v7:
            prog = dict(self._bench_progresso)
        return {
            "perfis": bench_mod.PERFIS_BENCHMARK,
            "cenarios": [{"id": k, "rotulo": r} for k, r in bench_mod.TODOS_CENARIOS],
            "baseline_v620": bench_mod.BASELINE_V620_REFERENCIA,
            "baseline_v700": bench_mod.BASELINE_V700_REFERENCIA,
            "historico": bench_mod.listar_benchmarks(limite=50),
            "execucao": prog,
        }

    def benchmarks_iniciar(self, dados: Dict[str, Any]) -> Dict[str, Any]:
        from app.web.estado import ErroApi
        perfil = str(dados.get("perfil") or "padrao").strip()
        cenarios = dados.get("cenarios")
        cfg_extra = dados.get("config") if isinstance(dados.get("config"), dict) else None
        sincrono = _bool(dados.get("sincrono", False))

        with self._lock_v7:
            if self._bench_thread and self._bench_thread.is_alive():
                raise ErroApi(409, "Já existe um benchmark em execução.")
            self._bench_stop.clear()
            if sincrono:
                res = bench_mod.executar_benchmark(perfil=perfil, cenarios_custom=cenarios, config_extra=cfg_extra, stop_event=self._bench_stop)
                self._bench_progresso = {"em_execucao": False, "atual": len(res["resultados"]), "total": len(res["resultados"]), "etapa": res["status"], "ultimo": res}
                return {"ok": True, "resultado": res}

            self._bench_progresso = {"em_execucao": True, "atual": 0, "total": 1, "etapa": "iniciando", "cenario": "", "rotulo": "Preparando...", "ultimo": None}

            def _rodar():
                def on_prog(p: Dict[str, Any]) -> None:
                    with self._lock_v7:
                        self._bench_progresso.update(p)
                        self._bench_progresso["em_execucao"] = True

                try:
                    res = bench_mod.executar_benchmark(
                        perfil=perfil, cenarios_custom=cenarios, config_extra=cfg_extra,
                        on_progresso=on_prog, stop_event=self._bench_stop,
                    )
                    with self._lock_v7:
                        self._bench_progresso.update({
                            "em_execucao": False, "etapa": res["status"],
                            "atual": len(res["resultados"]), "total": max(1, len(res["resultados"])),
                            "ultimo": res,
                        })
                except Exception as e:
                    with self._lock_v7:
                        self._bench_progresso.update({"em_execucao": False, "etapa": "erro", "erro": str(e)})

            self._bench_thread = threading.Thread(target=_rodar, name="BenchmarksSniper", daemon=True)
            self._bench_thread.start()
        return {"ok": True, "execucao": dict(self._bench_progresso)}

    def benchmarks_status(self) -> Dict[str, Any]:
        with self._lock_v7:
            return dict(self._bench_progresso)

    def benchmarks_cancelar(self) -> Dict[str, Any]:
        self._bench_stop.set()
        return {"ok": True, "mensagem": "Cancelamento do benchmark solicitado com segurança."}

    def benchmarks_comparar(self, query: Dict[str, List[str]]) -> Dict[str, Any]:
        from app.web.estado import ErroApi
        id_a = (query.get("a") or [""])[0]
        id_b = (query.get("b") or [""])[0]
        try:
            return bench_mod.comparar_benchmarks(id_a, id_b)
        except ValueError as e:
            raise ErroApi(400, str(e))

    def benchmarks_apagar(self, dados: Dict[str, Any]) -> Dict[str, Any]:
        bid = str(dados.get("id") or "").strip() or None
        dias = _inteiro(dados.get("dias"), None)
        removidos = bench_mod.apagar_benchmarks(bench_id=bid, dias_retencao=dias)
        return {"ok": True, "removidos": removidos}

    def benchmarks_exportar(self, formato: str, bench_id: str = "") -> Tuple[bytes, str, str]:
        from app.web.estado import ErroApi
        try:
            return bench_mod.exportar_benchmarks(formato=formato or "json", bench_id=bench_id or None)
        except ValueError as e:
            raise ErroApi(400, str(e))

    def salvar_config_academica(self, dados: Dict[str, Any]) -> Dict[str, Any]:
        """Ativa/desativa opções avançadas acadêmicas (como trancamento experimental)."""
        with self.lock:
            ac = dict(self.settings.get("academico") or {})
            if "habilitar_trancamento_experimental" in dados:
                ac["habilitar_trancamento_experimental"] = _bool(dados["habilitar_trancamento_experimental"])
            if "modo_simulacao_operacoes" in dados:
                ac["modo_simulacao_operacoes"] = _bool(dados["modo_simulacao_operacoes"])
            self.settings["academico"] = ac
            salvar_settings(self.settings)
        return {"ok": True, "academico": ac}
