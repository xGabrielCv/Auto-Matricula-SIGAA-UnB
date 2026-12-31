/* SIGAA Sniper 7.0.0 — Interface Web para Catálogo, Planejamento,
 * Minha Matrícula / Operações / Calendário e Desempenho / Benchmarks.
 *
 * Regras: zero innerHTML (100% DOM via h()/textContent), CSP 'self' estrita,
 * confirmações 409 tratadas via ponte nativa do app.js.
 */
"use strict";

(() => {
  const B = window.SniperV7Bridge;
  if (!B) return;
  const { $, $$, h, limpar, api, acao, toast, dialogo, confirmar, baixar, irPara, CARREGADORES, estadoApp, mostrarErro } = B;

  // ═══════════════════════════════════════════════════════════════════════
  // 1. 🔎 CATÁLOGO ACADÊMICO
  // ═══════════════════════════════════════════════════════════════════════
  const cat = { itens: [], selecionadas: new Map(), timerProg: null };

  function atualizarBotoesCatalogo() {
    const n = cat.selecionadas.size;
    $("#cat-add-monitor").disabled = n === 0;
    $("#cat-add-plano").disabled = n === 0;
    $("#cat-add-monitor").textContent = n ? `➕ Adicionar ${n} ao monitoramento` : "➕ Adicionar selecionadas ao monitoramento";
  }

  async function carregarCatalogo() {
    const q = new URLSearchParams();
    const vq = $("#cat-q").value.trim();
    if (vq) q.set("q", vq);
    if ($("#cat-periodo").value) q.set("periodo", $("#cat-periodo").value);
    if ($("#cat-campus").value) q.set("campus", $("#cat-campus").value);
    if ($("#cat-turno").value) q.set("turno", $("#cat-turno").value);
    q.set("ordenar_por", $("#cat-ordem").value || "codigo");
    if ($("#cat-com-vagas").checked) q.set("com_vagas", "1");
    q.set("limite", "120");

    let r;
    try { r = await api("GET", `/api/catalogo?${q.toString()}`); } catch (e) { mostrarErro(e); return; }
    cat.itens = r.itens || [];
    const st = r.status || {};

    // Popula filtros dinâmicos preservando seleção
    const selPer = $("#cat-periodo"), pAtual = selPer.value;
    limpar(selPer).append(h("option", { value: "" }, "Todos"), ...(st.periodos || []).map((p) => h("option", { value: p }, p)));
    selPer.value = (st.periodos || []).includes(pAtual) ? pAtual : "";
    const selCamp = $("#cat-campus"), cAtual = selCamp.value;
    limpar(selCamp).append(h("option", { value: "" }, "Todos"), ...(st.campi || []).map((c) => h("option", { value: c }, c)));
    selCamp.value = (st.campi || []).includes(cAtual) ? cAtual : "";

    $("#cat-status-texto").textContent = st.total_turmas
      ? `${st.total_turmas} turmas (${st.total_disciplinas} disciplinas) · Semestre vigente: ${st.semestre_vigente} · Próximo: ${st.proximo_semestre} · Atualizado: ${st.ultima_atualizacao || "nunca"}${st.obsoleto ? " (dados antigos)" : ""}`
      : `Catálogo local vazio · Semestre vigente: ${st.semestre_vigente} · Próximo: ${st.proximo_semestre}.`;
    $("#cat-limpar-demo").hidden = !st.contem_demo;
    const avisoCache = $("#cat-aviso-cache");
    avisoCache.hidden = !st.total_turmas;
    avisoCache.textContent = st.contem_demo
      ? `🎓 Atenção: o catálogo contém ${st.turmas_demo} turma(s) de DEMONSTRAÇÃO (fictícias). ${st.aviso_vagas_cache}`
      : (st.obsoleto
        ? `⚠️ Dados do catálogo antigos (${st.idade_horas ?? "?"}h). ${st.aviso_vagas_cache}`
        : `ℹ️ ${st.aviso_vagas_cache}`);

    renderProgressoCatalogo(r.atualizacao);
    const tbody = limpar($("#cat-linhas"));
    cat.itens.forEach((t) => {
      const chave = `${t.codigo}-${t.turma}-${t.periodo}`;
      const cb = h("input", {
        type: "checkbox", checked: cat.selecionadas.has(chave),
        onchange: () => { if (cb.checked) cat.selecionadas.set(chave, t); else cat.selecionadas.delete(chave); atualizarBotoesCatalogo(); },
      });
      const vagasTxt = `${t.vagas_disponiveis}/${t.vagas_ofertadas}`;
      const reqTxt = [t.prerequisitos ? `Pré: ${t.prerequisitos}` : "", t.corequisitos ? `Co: ${t.corequisitos}` : ""].filter(Boolean).join(" | ") || "—";
      tbody.append(h("tr", {},
        h("td", {}, cb),
        h("td", {},
          h("strong", {}, t.codigo),
          t.eh_demo ? h("span", { class: "selo-estado estado-planejada badge-demo-inline" }, "DEMO") : null,
          h("div", { class: "texto-suave" }, t.nome),
        ),
        h("td", {}, t.turma),
        h("td", {}, t.periodo),
        h("td", {}, t.professor),
        h("td", {}, h("div", {}, t.horario || "—"), h("div", { class: "texto-suave" }, t.horario_humano || "")),
        h("td", {}, h("div", {}, t.campus), h("div", { class: "texto-suave" }, t.local)),
        h("td", { class: "num" }, h("span", { class: `selo-estado ${t.vagas_disponiveis > 0 ? "estado-confirmada" : "estado-desatualizada"}` }, vagasTxt)),
        h("td", {}, reqTxt),
      ));
    });
    $("#cat-vazio").hidden = cat.itens.length > 0;
    $("#cat-contagem").textContent = `${cat.itens.length} exibida(s) de ${r.total} encontrada(s)`;
    atualizarBotoesCatalogo();
  }

  function renderProgressoCatalogo(prog) {
    const ativo = !!(prog && prog.em_execucao);
    $("#cat-cancelar").hidden = !ativo;
    $("#cat-atualizar").disabled = ativo;
    $("#cat-progresso").hidden = !ativo;
    if (ativo) {
      const pct = prog.total ? Math.round((prog.atual / prog.total) * 100) : 10;
      $("#cat-progresso-valor").style.width = `${Math.max(8, pct)}%`;
      $("#cat-status-texto").textContent = `Atualizando catálogo (${prog.atual}/${prog.total}): ${prog.departamento_nome || prog.etapa} · ${prog.turmas_salvas || 0} turmas salvas…`;
      if (!cat.timerProg) {
        cat.timerProg = setInterval(async () => {
          try {
            const st = await api("GET", "/api/catalogo/status");
            renderProgressoCatalogo(st.atualizacao);
            if (!st.atualizacao || !st.atualizacao.em_execucao) {
              clearInterval(cat.timerProg); cat.timerProg = null;
              toast("Atualização do catálogo finalizada.", "sucesso");
              carregarCatalogo();
            }
          } catch (e) { clearInterval(cat.timerProg); cat.timerProg = null; }
        }, 1200);
      }
    }
  }

  let catDebounce = null;
  $("#cat-q").addEventListener("input", () => { clearTimeout(catDebounce); catDebounce = setTimeout(carregarCatalogo, 220); });
  ["#cat-periodo", "#cat-campus", "#cat-turno", "#cat-ordem", "#cat-com-vagas"].forEach((s) => $(s).addEventListener("change", carregarCatalogo));
  $("#cat-demo").addEventListener("click", async (ev) => {
    const r = await acao("POST", "/api/catalogo/demo", {}, { botao: ev.currentTarget });
    if (r) { toast(`Catálogo demo populado (${r.turmas_salvas} turmas).`, "sucesso"); carregarCatalogo(); }
  });
  $("#cat-limpar-demo").addEventListener("click", async (ev) => {
    const r = await acao("POST", "/api/catalogo/limpar-demo", {}, { botao: ev.currentTarget });
    if (r) { toast(`${r.removidas} turma(s) de demonstração removida(s).`, "info"); carregarCatalogo(); }
  });
  $("#cat-atualizar").addEventListener("click", async (ev) => {
    const r = await acao("POST", "/api/catalogo/atualizar", {}, { botao: ev.currentTarget });
    if (r) { toast(r.mensagem, "info"); renderProgressoCatalogo(r.atualizacao); }
  });
  $("#cat-cancelar").addEventListener("click", async () => {
    const r = await acao("POST", "/api/catalogo/atualizar/cancelar", {});
    if (r) toast(r.mensagem, "aviso");
  });
  $("#cat-add-monitor").addEventListener("click", async (ev) => {
    const turmas = Array.from(cat.selecionadas.values());
    const r = await acao("POST", "/api/catalogo/adicionar", { turmas, agrupar_por_disciplina: true }, { botao: ev.currentTarget });
    if (r) {
      toast(r.mensagem, "sucesso");
      cat.selecionadas.clear();
      atualizarBotoesCatalogo();
      carregarCatalogo();
    }
  });
  $("#cat-add-plano").addEventListener("click", async () => {
    const turmas = Array.from(cat.selecionadas.values());
    if (!turmas.length) return;
    await carregarPlanejamento();
    const porCod = new Map();
    turmas.forEach((t) => {
      const it = porCod.get(t.codigo) || {
        codigo: t.codigo, nome: t.nome, departamento_id: t.departamento_id,
        turmas_principais: [], turmas_alternativas: [], prioridade: "normal",
        obrigatoria: false, creditos: t.creditos || 4, prerequisitos: t.prerequisitos || "", corequisitos: t.corequisitos || "",
      };
      if (!it.turmas_principais.includes(t.turma)) it.turmas_principais.push(t.turma);
      porCod.set(t.codigo, it);
    });
    const planoAtual = plan.atual || { nome: "Plano do Catálogo", periodo: turmas[0].periodo || "", itens: [], preferencias: {} };
    porCod.forEach((novo, cod) => {
      if (!(planoAtual.itens || []).some((x) => x.codigo === cod)) planoAtual.itens.push(novo);
    });
    const r = await acao("POST", "/api/planejador/planos", planoAtual);
    if (r) {
      toast(`${porCod.size} disciplina(s) enviada(s) para o plano '${r.plano.nome}'.`, "sucesso");
      cat.selecionadas.clear();
      irPara("planejamento");
    }
  });
  CARREGADORES.catalogo = carregarCatalogo;

  // ═══════════════════════════════════════════════════════════════════════
  // 2. 🗓️ PLANEJAMENTO ACADÊMICO
  // ═══════════════════════════════════════════════════════════════════════
  const plan = { planos: [], atual: null, ultimaSolucao: null };

  function lerListaTexto(id) {
    return ($(id).value || "").split(",").map((s) => s.trim()).filter(Boolean);
  }

  function preencherFormPlano(p) {
    plan.atual = p ? JSON.parse(JSON.stringify(p)) : { nome: "Plano A", periodo: "", itens: [], preferencias: {} };
    const pr = plan.atual.preferencias || {};
    $("#plan-nome").value = plan.atual.nome || "";
    $("#plan-periodo").value = plan.atual.periodo || "";
    $("#plan-pref-profs").value = (pr.professores_preferidos || []).join(", ");
    $("#plan-evit-profs").value = (pr.professores_evitados || []).join(", ");
    $("#plan-hor-indisp").value = (pr.horarios_indisponiveis || []).join(", ");
    $("#plan-excluidas").value = (pr.turmas_excluidas || []).join(", ");
    $("#plan-turnos-evit").value = (pr.turnos_evitados || []).join(", ");
    $("#plan-max-cred").value = pr.carga_max_creditos || 28;
    $("#plan-min-dias").checked = pr.minimizar_dias !== false;
    $("#plan-min-janelas").checked = pr.minimizar_janelas !== false;
    $("#plan-respeitar-pre").checked = pr.respeitar_prerequisitos !== false;
    renderItensPlano();
  }

  function coletarFormPlano() {
    const p = plan.atual || { itens: [] };
    return {
      id: p.id,
      nome: $("#plan-nome").value.trim() || "Plano de Matrícula",
      periodo: $("#plan-periodo").value.trim(),
      itens: p.itens || [],
      preferencias: {
        professores_preferidos: lerListaTexto("#plan-pref-profs"),
        professores_evitados: lerListaTexto("#plan-evit-profs"),
        horarios_indisponiveis: lerListaTexto("#plan-hor-indisp"),
        turmas_excluidas: lerListaTexto("#plan-excluidas"),
        turnos_evitados: lerListaTexto("#plan-turnos-evit"),
        carga_max_creditos: Number($("#plan-max-cred").value) || 28,
        minimizar_dias: $("#plan-min-dias").checked,
        minimizar_janelas: $("#plan-min-janelas").checked,
        respeitar_prerequisitos: $("#plan-respeitar-pre").checked,
      },
    };
  }

  function renderItensPlano() {
    const tbody = limpar($("#plan-itens"));
    (plan.atual && plan.atual.itens || []).forEach((it, idx) => {
      const turmas = [...(it.turmas_principais || []), ...(it.turmas_alternativas || []).map((t) => `${t} (alt)`)].join(", ") || "Todas do catálogo";
      tbody.append(h("tr", {},
        h("td", {}, h("strong", {}, it.codigo), it.nome && it.nome !== it.codigo ? h("div", { class: "texto-suave" }, it.nome) : null),
        h("td", {}, turmas),
        h("td", {}, it.prioridade),
        h("td", {}, it.obrigatoria ? "Sim" : "Não"),
        h("td", {}, h("button", { type: "button", class: "botao botao-fantasma botao-pequeno", onclick: () => { plan.atual.itens.splice(idx, 1); renderItensPlano(); } }, "Remover")),
      ));
    });
  }

  async function carregarPlanejamento() {
    let r;
    try { r = await api("GET", "/api/planejador/planos"); } catch (e) { mostrarErro(e); return; }
    plan.planos = r.planos || [];
    const sel = limpar($("#plan-select"));
    if (!plan.planos.length) {
      sel.append(h("option", { value: "" }, "(Nenhum plano salvo ainda)"));
      preencherFormPlano({ nome: "Plano A", periodo: (r.semestres && r.semestres.vigente) || "", itens: [], preferencias: r.preferencias_padrao || {} });
      return;
    }
    plan.planos.forEach((p) => sel.append(h("option", { value: p.id }, `${p.nome} (${p.periodo} · ${(p.itens || []).length} disc.)`)));
    const alvo = (plan.atual && plan.planos.find((x) => x.id === plan.atual.id)) || plan.planos[0];
    sel.value = alvo.id;
    preencherFormPlano(alvo);
  }

  $("#plan-select").addEventListener("change", () => {
    const p = plan.planos.find((x) => x.id === $("#plan-select").value);
    if (p) preencherFormPlano(p);
  });
  $("#plan-novo").addEventListener("click", () => {
    preencherFormPlano({ nome: `Plano ${plan.planos.length + 1}`, periodo: $("#plan-periodo").value || "", itens: [], preferencias: {} });
    toast("Novo plano em edição — adicione disciplinas e clique em Salvar.", "info");
  });
  $("#plan-add-item").addEventListener("click", () => {
    const cod = $("#plan-add-codigo").value.trim().toUpperCase();
    if (!cod) { toast("Informe o código da disciplina.", "aviso"); return; }
    const turmas = ($("#plan-add-turmas").value || "").split(",").map((s) => s.trim()).filter(Boolean);
    plan.atual = plan.atual || { itens: [] };
    plan.atual.itens = (plan.atual.itens || []).filter((x) => x.codigo !== cod);
    plan.atual.itens.push({
      codigo: cod, nome: cod, departamento_id: 0,
      turmas_principais: turmas.slice(0, 1), turmas_alternativas: turmas.slice(1),
      prioridade: $("#plan-add-prio").value, obrigatoria: $("#plan-add-obrig").checked, creditos: 4,
    });
    $("#plan-add-codigo").value = ""; $("#plan-add-turmas").value = "";
    renderItensPlano();
  });
  $("#plan-salvar").addEventListener("click", async (ev) => {
    const r = await acao("POST", "/api/planejador/planos", coletarFormPlano(), { botao: ev.currentTarget });
    if (r) { plan.atual = r.plano; toast(`Plano '${r.plano.nome}' salvo.`, "sucesso"); carregarPlanejamento(); }
  });
  $("#plan-remover").addEventListener("click", async () => {
    if (!plan.atual || !plan.atual.id) return;
    if (!await confirmar("Remover plano", `Deseja remover o plano '${plan.atual.nome}'?`, "Remover", true)) return;
    const r = await acao("POST", `/api/planejador/planos/${plan.atual.id}/remover`, {});
    if (r) { plan.atual = null; toast("Plano removido.", "info"); carregarPlanejamento(); }
  });
  $("#plan-duplicar").addEventListener("click", async (ev) => {
    if (!plan.atual || !plan.atual.id) { toast("Salve o plano antes de duplicar.", "aviso"); return; }
    const r = await acao("POST", `/api/planejador/planos/${plan.atual.id}/duplicar`, {}, { botao: ev.currentTarget });
    if (r) { plan.atual = r.plano; toast(`Plano duplicado como '${r.plano.nome}'.`, "sucesso"); carregarPlanejamento(); }
  });
  $("#plan-exportar").addEventListener("click", () => {
    if (!plan.atual || !plan.atual.id) { toast("Salve o plano antes de exportar.", "aviso"); return; }
    baixar(`/api/planejador/planos/${plan.atual.id}/exportar`, `plano_${plan.atual.id}.json`);
  });
  $("#plan-importar").addEventListener("click", async () => {
    const ta = h("textarea", { rows: 8, placeholder: "Cole o conteúdo JSON do plano exportado..." });
    const ok = await dialogo({
      titulo: "Importar plano (JSON)", nos: ta,
      botoes: [{ rotulo: "Cancelar", valor: false }, { rotulo: "Importar", valor: true, classe: "botao-primario" }],
    });
    if (!ok || !ta.value.trim()) return;
    const r = await acao("POST", "/api/planejador/importar", { conteudo: ta.value });
    if (r) { plan.atual = r.plano; toast(`Plano '${r.plano.nome}' importado.`, "sucesso"); carregarPlanejamento(); }
  });
  $("#plan-otimizar").addEventListener("click", async (ev) => {
    const dados = coletarFormPlano();
    const r = await acao("POST", "/api/planejador/otimizar", { plano: dados, considerar_minha_matricula: true }, { botao: ev.currentTarget });
    if (!r) return;
    const est = r.estatisticas || {};
    const modoBusca = est.exata === false ? `aproximada — limite: ${est.motivo_truncamento || "atingido"}` : "busca exata";
    $("#plan-opt-resumo").textContent = `${(r.solucoes || []).length} combinação(ões) viável(is) calculada(s) em ${est.tempo_ms} ms (${est.nos_explorados} nós, ${modoBusca}, 100% local).`;
    const alertas = limpar($("#plan-opt-alertas"));
    (r.conflitos_obrigatorias || []).forEach((c) => alertas.append(h("p", { class: "alerta alerta-erro" }, `❌ ${c}`)));
    Object.entries(r.bloqueadas || {}).forEach(([cod, mot]) => alertas.append(h("p", { class: "alerta alerta-aviso" }, `⚠️ ${cod}: ${mot}`)));

    const cont = limpar($("#plan-opt-solucoes"));
    plan.ultimaSolucao = (r.solucoes && r.solucoes[0]) || null;
    (r.solucoes || []).forEach((sol, idx) => {
      const m = sol.metricas || {};
      const card = h("div", { class: "solucao-card" },
        h("div", { class: "cartao-cabecalho" },
          h("strong", {}, `Opção #${idx + 1} · ${sol.escolhidas.length} disciplina(s) · ${sol.creditos_planejados} créd.`),
          h("span", { class: "texto-suave" }, `${m.dias_campus} dia(s) · ${m.janelas_min} min de janela`),
        ),
        h("ul", {}, sol.escolhidas.map((e) => h("li", {}, `${e.codigo}-${e.turma} (${e.horario_humano || e.horario || "A definir"}) — ${e.professor}`))),
        (sol.fora || []).length
          ? h("p", { class: "dica" }, "Deixadas de fora: " + sol.fora.map((c) => `${c} (${(sol.motivos_fora || {})[c] || "—"})`).join("; "))
          : null,
        h("button", {
          type: "button", class: "botao botao-secundario botao-pequeno",
          onclick: () => { plan.ultimaSolucao = sol; toast(`Opção #${idx + 1} selecionada para envio ao monitoramento.`, "info"); },
        }, "Selecionar esta grade"),
      );
      cont.append(card);
    });
  });
  $("#plan-aplicar-motor").addEventListener("click", async (ev) => {
    const salvo = await acao("POST", "/api/planejador/planos", coletarFormPlano());
    if (!salvo) return;
    plan.atual = salvo.plano;
    const r = await acao("POST", "/api/planejador/aplicar", {
      plano_id: plan.atual.id, solucao: plan.ultimaSolucao, incluir_alternativas: true,
    }, { botao: ev.currentTarget });
    if (r) toast(r.mensagem, "sucesso");
  });
  CARREGADORES.planejamento = carregarPlanejamento;

  // ═══════════════════════════════════════════════════════════════════════
  // 3. 🎓 MINHA MATRÍCULA, OPERAÇÕES E CALENDÁRIO
  // ═══════════════════════════════════════════════════════════════════════
  function renderGradeSemanal(container, grade) {
    limpar(container);
    if (!grade || !grade.linhas) { container.append(h("p", { class: "vazio" }, "Sem horários para exibir.")); return; }
    const dias = [["2", "Seg"], ["3", "Ter"], ["4", "Qua"], ["5", "Qui"], ["6", "Sex"], ["7", "Sáb"]];
    const linhasVisiveis = grade.linhas.filter((l) => !l.vazio);
    if (!linhasVisiveis.length) { container.append(h("p", { class: "vazio" }, "Nenhuma aula com horário definido nesta grade.")); return; }
    const tbl = h("table", { class: "tabela grade-semanal" },
      h("thead", {}, h("tr", {}, h("th", {}, "Horário"), ...dias.map(([, n]) => h("th", {}, n)))),
      h("tbody", {}, linhasVisiveis.map((l) => h("tr", {},
        h("td", {}, h("strong", {}, l.rotulo), h("div", { class: "texto-suave" }, l.faixa)),
        ...dias.map(([d]) => {
          const itens = l.dias[d] || [];
          const conflito = itens.length > 1;
          return h("td", {}, itens.map((it) => h("div", { class: `grade-celula-item estado-${it.status || "confirmada"}${conflito ? " grade-celula-conflito" : ""}` },
            h("strong", {}, `${it.codigo}-${it.turma}`),
            h("div", {}, it.local || ""),
          )));
        }),
      ))),
    );
    container.append(tbl);
  }

  async function carregarMinhaMatricula() {
    let r;
    try { r = await api("GET", "/api/minha-matricula"); } catch (e) { mostrarErro(e); return; }
    const snap = r.snapshot || {};
    $("#mat-limpar-demo").hidden = !snap.simulada;
    $("#mat-status").textContent = snap.sincronizada
      ? `Semestre ${snap.periodo} · ${snap.disciplinas.length} disciplina(s) · ${snap.carga_horaria_total}h (${snap.creditos_total} créditos) · Sincronizado em ${snap.sincronizado_em} (${snap.fonte})${snap.simulada ? " · MODO DEMONSTRAÇÃO (SIMULADO)" : ""}${snap.desatualizada ? " · DESATUALIZADA" : ""}`
      : (snap.conta_diferente
        ? "O snapshot anterior pertence a outra matrícula. Sincronize com a conta atual ou carregue o Modo Demo."
        : "Ainda não sincronizado com o SIGAA. Clique em 'Sincronizar com o SIGAA' ou 'Carregar Demo'.");
    $("#mat-cumpridas").value = (snap.cumpridas || []).join(", ");

    const leg = limpar($("#mat-legenda"));
    Object.entries(r.legenda_estados || {}).forEach(([k, v]) => {
      leg.append(h("span", { class: `selo-estado estado-${k}`, title: v }, k));
    });

    const conf = limpar($("#mat-conflitos"));
    ((r.grade_completa && r.grade_completa.conflitos) || []).forEach((c) => {
      conf.append(h("p", { class: "alerta alerta-erro" }, `⚠️ ${c.descricao}`));
    });
    (r.sobreposicoes_codigo || []).forEach((s) => {
      conf.append(h("p", { class: "alerta alerta-aviso" }, `⚠️ ${s.aviso}`));
    });
    (r.operacoes_incertas || []).forEach((op) => {
      conf.append(h("p", { class: "alerta alerta-erro" }, `❗ Operação INCERTA (${op.id}): ${op.tipo} ${op.codigo_origem}-${op.turma_origem} — confira no SIGAA e use Reconciliar.`));
    });

    const tbody = limpar($("#mat-linhas"));
    (snap.disciplinas || []).forEach((d) => {
      tbody.append(h("tr", {},
        h("td", {}, h("span", { class: `selo-estado estado-${d.status}` }, d.status)),
        h("td", {}, h("strong", {}, d.codigo), h("div", { class: "texto-suave" }, d.nome)),
        h("td", {}, d.turma),
        h("td", {}, d.professor),
        h("td", {}, h("div", {}, d.horario), h("div", { class: "texto-suave" }, d.horario_humano)),
        h("td", {}, d.local),
        h("td", { class: "num" }, `${d.carga_horaria}h`),
      ));
    });
    $("#mat-vazio").hidden = (snap.disciplinas || []).length > 0;
    renderGradeSemanal($("#mat-grade-wrap"), r.grade_completa);
  }

  async function carregarOperacoesAcademicas() {
    let r;
    try { r = await api("GET", "/api/academico/operacoes"); } catch (e) { mostrarErro(e); return; }
    $("#op-tranc-exp").checked = !!r.trancamento_experimental_ativo;
    const lista = limpar($("#op-lista"));
    const ops = r.operacoes || [];
    if (!ops.length) { lista.append(h("p", { class: "vazio" }, "Nenhuma operação acadêmica registrada.")); return; }
    const reconciliaveis = new Set(["incerta", "parcialmente_concluida", "destino_pendente", "retirada_confirmada", "conferencia_manual"]);
    const cancelaveis = new Set(["planejada", "aguardando_disponibilidade", "aguardando_validacao", "aguardando_confirmacao"]);
    ops.forEach((op) => {
      const alvo = op.tipo === "troca" ? `${op.codigo_origem}-${op.turma_origem} → ${op.codigo_destino}-${op.turma_destino}` : `${op.codigo_origem}-${op.turma_origem}`;
      const det = op.detalhes || {};
      const orig = det.origem || {};
      const dest = det.destino || null;
      const vagasD = det.vagas_destino || null;
      const botoes = h("div", { class: "acoes acoes-compactas" });
      if (op.estado === "aguardando_confirmacao") {
        botoes.append(
          h("button", {
            type: "button", class: `botao ${op.dry_run ? "botao-primario" : "botao-perigo"} botao-pequeno`,
            onclick: async (ev) => {
              const res = await acao("POST", `/api/academico/operacoes/${op.id}/executar`, {}, { botao: ev.currentTarget });
              if (res) { toast(res.operacao.mensagem, res.operacao.estado === "incerta" || res.operacao.estado === "parcialmente_concluida" ? "aviso" : "sucesso"); carregarOperacoesAcademicas(); }
            },
          }, op.dry_run ? "🧪 Executar Simulação" : "⚠️ Confirmar e Executar Real"),
        );
      }
      if (cancelaveis.has(op.estado)) {
        botoes.append(h("button", {
          type: "button", class: "botao botao-fantasma botao-pequeno",
          onclick: async () => { await acao("POST", `/api/academico/operacoes/${op.id}/cancelar`, {}); carregarOperacoesAcademicas(); },
        }, "Cancelar"));
      }
      if (reconciliaveis.has(op.estado)) {
        botoes.append(h("button", {
          type: "button", class: "botao botao-secundario botao-pequeno",
          onclick: async () => {
            const res = await acao("POST", `/api/academico/operacoes/${op.id}/reconciliar`, {});
            if (res) { toast(res.operacao.mensagem, "info"); carregarOperacoesAcademicas(); }
          },
        }, "🔄 Reconciliar com Minha Matrícula"));
      }
      const metaGrid = h("div", { class: "op-meta-grid" },
        h("div", {},
          h("strong", {}, `Origem: ${op.codigo_origem}-${op.turma_origem}`),
          h("div", { class: "texto-suave" }, `${orig.professor || "Professor a consultar"} · ${orig.horario_humano || orig.horario || "Horário não informado"}`),
        ),
        dest ? h("div", {},
          h("strong", {}, `Destino: ${op.codigo_destino}-${op.turma_destino}`),
          h("div", { class: "texto-suave" }, `${dest.professor || "Professor a consultar"} · ${dest.horario_humano || dest.horario || "Horário não informado"}`),
          vagasD ? h("div", { class: "texto-suave" }, `Vagas observadas: ${vagasD.observadas ?? "?"} (${vagasD.origem}${vagasD.obsoleto ? " · cache antigo" : ""})`) : null,
        ) : null,
      );
      const etapas = (op.eventos && op.eventos.length)
        ? h("details", {},
          h("summary", {}, `Histórico das etapas (${op.eventos.length})`),
          h("ul", { class: "op-etapas" }, op.eventos.map((e) => h("li", {}, `${e.hora} · [${e.estado}] ${e.detalhe}`))),
        )
        : null;
      lista.append(h("div", { class: "op-card" },
        h("div", { class: "cartao-cabecalho" },
          h("strong", {}, `${op.tipo.toUpperCase()} · ${alvo} (${op.periodo})`),
          h("span", { class: `selo-estado estado-${op.estado}` }, op.estado_rotulo),
        ),
        h("p", { class: "texto-suave" }, `${op.criado_em_txt} · ${op.dry_run ? "DRY RUN (simulação)" : "REAL"}${op.experimental ? " · EXPERIMENTAL (não validado no SIGAA real)" : ""}`),
        metaGrid,
        h("p", {}, op.mensagem),
        etapas,
        botoes,
      ));
    });
  }

  function badgeSituacaoCal(sit) {
    if (sit === "em_andamento") return h("span", { class: "selo-estado estado-confirmada" }, "Em andamento");
    if (sit === "futuro") return h("span", { class: "selo-estado estado-planejada" }, "Futuro");
    return h("span", { class: "selo-estado estado-desatualizada" }, "Encerrado");
  }

  function renderBlocoPeriodoCal(per, info, r) {
    const tagSem = info.eh_vigente ? " · Semestre vigente" : (info.eh_proximo ? " · Próximo semestre" : "");
    return h("div", { class: "cal-periodo" },
      h("div", { class: "cartao-cabecalho" },
        h("div", {},
          h("strong", {}, `Semestre ${per}${tagSem}`),
          h("div", { class: "texto-suave" }, `Fonte: ${info.fonte || r.fonte_oficial}`),
        ),
        h("div", { class: "acoes acoes-compactas" },
          h("span", { class: `selo-estado ${info.conferido ? "estado-confirmada" : "estado-pendente"}` }, info.procedencia_rotulo || (info.conferido ? "Confirmado manualmente" : "Não conferido")),
          h("button", {
            type: "button", class: "botao botao-secundario botao-pequeno",
            onclick: async () => {
              const res = await acao("POST", "/api/calendario/confirmar", { periodo: per });
              if (res) { toast(`Calendário ${per} marcado como conferido.`, "sucesso"); carregarCalendario(); }
            },
          }, info.conferido ? "✅ Reconfirmar" : "✅ Confirmar datas"),
        ),
      ),
      h("ul", { class: "cal-lista-janelas" }, (info.janelas || []).map((j) => h("li", { class: j.situacao || "" },
        h("div", {},
          h("strong", {}, j.rotulo || (r.rotulos || {})[j.tipo] || j.tipo),
          h("div", { class: "texto-suave" }, j.intervalo_br || `${j.inicio} — ${j.fim}`),
        ),
        badgeSituacaoCal(j.situacao),
      ))),
    );
  }

  async function carregarCalendario() {
    let r;
    try { r = await api("GET", "/api/calendario"); } catch (e) { mostrarErro(e); return; }
    $("#cal-status").textContent = `Semestre vigente: ${r.semestre_vigente} · Próximo: ${r.proximo_semestre} · ${r.fuso || "Horário de Brasília"} · Última consulta SAA: ${r.ultima_consulta_saa || "ainda não consultada"}`;

    const ativasWrap = limpar($("#cal-ativas"));
    const destaques = [
      ...(r.janelas_ativas || []).map((j) => ({ ...j, _ativo: true })),
      ...(r.proximas_janelas || []).slice(0, 4).map((j) => ({ ...j, _ativo: false })),
    ];
    if (destaques.length) {
      const grid = h("div", { class: "cal-destaques" }, destaques.map((j) => h("div", { class: `cal-evento-card${j._ativo ? " ativo" : ""}` },
        h("div", { class: "cal-evento-topo" },
          h("strong", {}, `${j.rotulo} (${j.periodo})`),
          badgeSituacaoCal(j._ativo ? "em_andamento" : "futuro"),
        ),
        h("div", { class: "cal-evento-data" }, j.intervalo_br || `${j.inicio} — ${j.fim}`),
        h("div", { class: "texto-suave" },
          (j._ativo ? "Em andamento agora" : `Faltam ${j.dias_restantes} dia(s)`) + ` · ${j.procedencia_rotulo || (j.conferido ? "Confirmado" : "Não conferido")}`,
        ),
      )));
      ativasWrap.append(h("h3", { class: "desemp-secao-titulo" }, "Destaques & Próximos Prazos"), grid);
    }

    const cont = limpar($("#cal-periodos"));
    const entradas = Object.entries(r.periodos || {});
    const atuais = entradas.filter(([, info]) => !info.semestre_passado);
    const passados = entradas.filter(([, info]) => info.semestre_passado);

    atuais.forEach(([per, info]) => cont.append(renderBlocoPeriodoCal(per, info, r)));
    if (passados.length) {
      const det = h("details", { class: "cal-passado" },
        h("summary", {}, `Semestres anteriores (${passados.length}) — clique para expandir`),
        ...passados.map(([per, info]) => renderBlocoPeriodoCal(per, info, r)),
      );
      cont.append(det);
    }
  }

  $$("#mat-abas [role=tab]").forEach((b) => b.addEventListener("click", () => {
    const aba = b.dataset.aba;
    $$("#mat-abas [role=tab]").forEach((x) => x.setAttribute("aria-selected", String(x === b)));
    ["grade", "operacoes", "calendario"].forEach((a) => { $(`#painel-mat-${a}`).hidden = a !== aba; });
    if (aba === "grade") carregarMinhaMatricula();
    if (aba === "operacoes") carregarOperacoesAcademicas();
    if (aba === "calendario") carregarCalendario();
  }));
  $("#mat-sync").addEventListener("click", async (ev) => {
    const r = await acao("POST", "/api/minha-matricula/sincronizar", { demo: false }, { botao: ev.currentTarget });
    if (r) { toast(`Sincronizado: ${r.quantidade} disciplina(s).`, "sucesso"); carregarMinhaMatricula(); }
  });
  $("#mat-sync-demo").addEventListener("click", async (ev) => {
    const r = await acao("POST", "/api/minha-matricula/sincronizar", { demo: true }, { botao: ev.currentTarget });
    if (r) { toast(`Matrícula demo carregada (${r.quantidade} disciplinas em arquivo isolado).`, "sucesso"); carregarMinhaMatricula(); }
  });
  $("#mat-limpar-demo").addEventListener("click", async (ev) => {
    const r = await acao("POST", "/api/minha-matricula/limpar-demo", {}, { botao: ev.currentTarget });
    if (r) { toast("Matrícula de demonstração limpa.", "info"); carregarMinhaMatricula(); }
  });
  $("#mat-salvar-cumpridas").addEventListener("click", async (ev) => {
    const r = await acao("POST", "/api/minha-matricula/cumpridas", { cumpridas: $("#mat-cumpridas").value }, { botao: ev.currentTarget });
    if (r) toast(r.mensagem, "sucesso");
  });
  $("#op-tipo").addEventListener("change", () => { $("#op-bloco-destino").hidden = $("#op-tipo").value !== "troca"; });
  $("#op-tranc-exp").addEventListener("change", async () => {
    await acao("POST", "/api/academico/config", { habilitar_trancamento_experimental: $("#op-tranc-exp").checked });
    toast($("#op-tranc-exp").checked ? "Trancamento experimental habilitado (use com cautela)." : "Trancamento experimental desabilitado.", "aviso");
  });
  $("#op-preparar").addEventListener("click", async (ev) => {
    const r = await acao("POST", "/api/academico/operacoes/preparar", {
      tipo: $("#op-tipo").value,
      codigo_origem: $("#op-cod-orig").value,
      turma_origem: $("#op-tur-orig").value,
      codigo_destino: $("#op-cod-dest").value,
      turma_destino: $("#op-tur-dest").value,
      dry_run: $("#op-dry-run").checked,
    }, { botao: ev.currentTarget });
    if (r) { toast(`Operação ${r.operacao.id} validada e aguardando confirmação.`, "info"); carregarOperacoesAcademicas(); }
  });
  $("#cal-atualizar").addEventListener("click", async (ev) => {
    const r = await acao("POST", "/api/calendario/atualizar-saa", {}, { botao: ev.currentTarget });
    if (r) { toast(`SAA consultada: ${r.documentos} documento(s), ${(r.mudancas || []).length} mudança(s).`, "sucesso"); carregarCalendario(); }
  });
  $("#mat-ics").addEventListener("click", () => baixar("/api/minha-matricula/grade.ics", "grade_de_aulas.ics"));
  $("#cal-ics").addEventListener("click", () => baixar("/api/calendario/exportar.ics", "calendario_unb.ics"));
  CARREGADORES["minha-matricula"] = () => { carregarMinhaMatricula(); carregarOperacoesAcademicas(); carregarCalendario(); };

  // ═══════════════════════════════════════════════════════════════════════
  // 4. ⚡ DESEMPENHO EM TEMPO REAL E CENTRAL DE BENCHMARKS
  // ═══════════════════════════════════════════════════════════════════════
  const bench = { timerProg: null, timerRec: null };

  function fmtNum(v, casas = 2) {
    if (v === null || v === undefined || Number.isNaN(Number(v))) return null;
    return Number(v).toLocaleString("pt-BR", { minimumFractionDigits: 0, maximumFractionDigits: casas });
  }

  function cardMetrica(rotulo, valor, unidade = "", detalhe = "") {
    const semDados = valor === null || valor === undefined || valor === "";
    return h("div", { class: "card-metrica" },
      h("div", { class: "rotulo" }, rotulo),
      h("div", { class: "valor-linha" },
        h("strong", { class: `valor${semDados ? " sem-dados" : ""}` }, semDados ? "—" : String(valor)),
        (!semDados && unidade) ? h("span", { class: "unidade" }, unidade) : null,
      ),
      detalhe ? h("div", { class: "detalhe" }, detalhe) : null,
    );
  }

  async function carregarRecursos() {
    if (estadoApp.telaAtual !== "desempenho" || estadoApp.encerrado) return;
    let r;
    try { r = await api("GET", "/api/desempenho/recursos"); } catch (e) { return; }
    const app = r.app || {}, sys = r.sistema || {}, mot = r.motor || {}, arm = r.armazenamento || {};

    const cApp = limpar($("#rec-cards-app"));
    cApp.append(
      cardMetrica(
        "RAM do SIGAA Sniper",
        fmtNum(app.ram_atual_mb, 2),
        "MB",
        `Média: ${fmtNum(app.ram_media_mb, 2) ?? "—"} MB · Pico: ${fmtNum(app.ram_pico_mb, 2) ?? "—"} MB`,
      ),
      cardMetrica(
        "CPU do SIGAA Sniper",
        app.cpu_atual_pct !== null ? fmtNum(app.cpu_atual_pct, 1) : "Coletando…",
        app.cpu_atual_pct !== null ? "%" : "",
        `Média: ${fmtNum(app.cpu_media_pct, 1) ?? "—"}% · Pico: ${fmtNum(app.cpu_pico_pct, 1) ?? "—"}%`,
      ),
      cardMetrica(
        "Crescimento de Memória",
        app.crescimento_memoria_mb !== null ? `${app.crescimento_memoria_mb >= 0 ? "+" : ""}${fmtNum(app.crescimento_memoria_mb, 2)}` : null,
        "MB",
        `RAM inicial: ${fmtNum(app.ram_inicial_mb, 2) ?? "—"} MB`,
      ),
      cardMetrica(
        "Threads e Uptime",
        String(app.threads ?? "—"),
        "threads",
        `Ativo há ${Math.round(r.uptime_app_seg || 0)} s · PID ${r.pid}`,
      ),
    );

    const cSys = limpar($("#rec-cards-sys"));
    cSys.append(
      cardMetrica(
        "CPU Total do Computador",
        sys.cpu_total_pct !== null ? fmtNum(sys.cpu_total_pct, 1) : "Coletando…",
        sys.cpu_total_pct !== null ? "%" : "",
        `${r.num_cpus_logicos} CPUs lógicos detectados`,
      ),
      cardMetrica(
        "RAM Total do Computador",
        sys.ram ? fmtNum(sys.ram.percentual, 0) : null,
        "%",
        sys.ram ? `${fmtNum(sys.ram.usada_mb, 0)} / ${fmtNum(sys.ram.total_mb, 0)} MB usados` : "Indisponível neste SO",
      ),
      cardMetrica(
        "RAM Disponível no PC",
        sys.ram ? fmtNum(sys.ram.disponivel_mb / 1024, 2) : null,
        "GB",
        sys.ram ? `${fmtNum(sys.ram.disponivel_mb, 0)} MB livres no sistema` : "",
      ),
    );

    const cMot = limpar($("#rec-cards-motor"));
    cMot.append(
      cardMetrica(
        "Estado do Motor",
        mot.em_execucao ? `${mot.workers_ativos}/${mot.workers_total}` : "Parado",
        mot.em_execucao ? "workers" : "",
        `Tarefas ativas: ${mot.tarefas_ativas ?? 0} · Disjuntor: ${mot.disjuntor_estado || "fechado"}`,
      ),
      cardMetrica(
        "Latência & Estabilidade",
        mot.latencia_recente_ms !== null ? fmtNum(mot.latencia_recente_ms, 1) : "—",
        mot.latencia_recente_ms !== null ? "ms" : "",
        `Erros: ${mot.erros_total ?? 0} · Reconexões: ${mot.reconexoes ?? 0}`,
      ),
      cardMetrica(
        "Espaço Livre em Disco",
        arm.disco ? fmtNum(arm.disco.livre_gb, 2) : null,
        "GB",
        arm.disco ? `${fmtNum(arm.disco.percentual, 1)}% em uso (${fmtNum(arm.disco.total_gb, 0)} GB total)` : "",
      ),
      cardMetrica(
        "Bancos Locais & Logs",
        fmtNum((arm.historico_mb || 0) + (arm.catalogo_mb || 0) + (arm.benchmarks_mb || 0) + (arm.logs_mb || 0), 2),
        "MB",
        `Hist: ${fmtNum(arm.historico_mb, 2)} · Cat: ${fmtNum(arm.catalogo_mb, 2)} · Bench: ${fmtNum(arm.benchmarks_mb, 2)} · Logs: ${fmtNum(arm.logs_mb, 2)} MB`,
      ),
    );

    if (window.Graficos) {
      const hist = Array.isArray(r.historico) ? r.historico : [];
      const figRam = $("#graf-rec-ram");
      const figCpu = $("#graf-rec-cpu");
      if (hist.length >= 2) {
        const ptsRam = hist.filter((p) => p.ram_app_mb !== null && p.ram_app_mb !== undefined).map((p) => [p.t, p.ram_app_mb]);
        const ptsCpu = hist.filter((p) => p.cpu_app_pct !== null && p.cpu_app_pct !== undefined).map((p) => [p.t, p.cpu_app_pct]);
        if (ptsRam.length >= 2) {
          window.Graficos.serieTempo(figRam, {
            series: [{ nome: "RAM do processo (MB)", cor: 1, pontos: ptsRam }],
            tipo: "linha", unidade: " MB",
            formatar: (v) => `${fmtNum(v, 2)} MB`,
            vazio: "Aguardando amostras de RAM…",
          });
        } else {
          window.Graficos.vazio(figRam, "Coletando amostras de RAM do processo (aguarde ~2,5s para a 2ª amostra)…");
        }
        if (ptsCpu.length >= 2) {
          window.Graficos.serieTempo(figCpu, {
            series: [{ nome: "CPU do processo (%)", cor: 2, pontos: ptsCpu }],
            tipo: "linha", unidade: "%",
            formatar: (v) => `${fmtNum(v, 1)}%`,
            vazio: "Aguardando amostras de CPU…",
          });
        } else {
          window.Graficos.vazio(figCpu, "Coletando amostras de CPU do processo (aguarde ~2,5s para a 2ª amostra)…");
        }
      } else {
        window.Graficos.vazio(figRam, "Aguardando a 2ª amostra real (~2,5s) para desenhar o histórico de RAM…");
        window.Graficos.vazio(figCpu, "Aguardando a 2ª amostra real (~2,5s) para desenhar o histórico de CPU…");
      }
    }
  }

  function renderResultadoBenchmark(reg) {
    const cont = limpar($("#bench-ultimo-resultado"));
    if (!reg || !reg.resultados) return;
    const hw = reg.hardware || {};
    cont.append(
      h("h3", {}, `Resultado: ${reg.id} (${reg.perfil} · v${reg.versao} · ${reg.duracao_seg}s · ${reg.status})`),
      h("p", { class: "texto-suave" }, `Ambiente: ${hw.so || "?"} · Python ${hw.python || "?"} · ${hw.cpus_logicos || "?"} CPUs`),
      h("div", { class: "tabela-rolavel" }, h("table", { class: "tabela" },
        h("thead", {}, h("tr", {}, ["Cenário", "Status", "Duração", "Resumo verificável"].map((c) => h("th", {}, c)))),
        h("tbody", {}, Object.entries(reg.resultados).map(([, res]) => h("tr", {},
          h("td", {}, res.rotulo || "—"),
          h("td", {}, h("span", { class: `selo-estado ${res.ok ? "estado-confirmada" : "estado-incerta"}` }, res.ok ? "OK" : "Falha")),
          h("td", { class: "num" }, `${res.duracao_ms ?? "—"} ms`),
          h("td", {}, res.resumo || res.erro || "—"),
        ))),
      )),
    );
  }

  async function carregarBenchmarks() {
    let r;
    try { r = await api("GET", "/api/benchmarks"); } catch (e) { mostrarErro(e); return; }
    const hist = r.historico || [];
    const tbody = limpar($("#bench-hist-linhas"));
    hist.forEach((b) => {
      const tr = h("tr", { class: "linha-clicavel", onclick: () => renderResultadoBenchmark(b) },
        h("td", {}, b.criado_em_txt),
        h("td", {}, b.id),
        h("td", {}, `v${b.versao}`),
        h("td", {}, b.perfil),
        h("td", {}, b.status),
        h("td", { class: "num" }, `${b.duracao_seg}s`),
      );
      tbody.append(tr);
    });
    const selA = limpar($("#bench-comp-a")), selB = limpar($("#bench-comp-b"));
    const opcoes = [
      { id: "baseline-v6.2.0", rotulo: "Baseline v6.2.0 (referência medida)" },
      { id: "baseline-v7.0.0", rotulo: "Baseline v7.0.0 (referência medida)" },
      ...hist.map((b) => ({ id: b.id, rotulo: `${b.id} (v${b.versao} · ${b.perfil})` })),
    ];
    opcoes.forEach((o) => { selA.append(h("option", { value: o.id }, o.rotulo)); selB.append(h("option", { value: o.id }, o.rotulo)); });
    if (hist.length) {
      selB.value = hist[0].id;
      renderResultadoBenchmark(hist[0]);
    }
    atualizarProgressoBench(r.execucao);
  }

  function atualizarProgressoBench(prog) {
    const ativo = !!(prog && prog.em_execucao);
    $("#bench-iniciar").disabled = ativo;
    $("#bench-cancelar").disabled = !ativo;
    $("#bench-progresso").hidden = !ativo;
    if (ativo) {
      const pct = prog.total ? Math.round((prog.atual / prog.total) * 100) : 10;
      $("#bench-progresso-valor").style.width = `${Math.max(8, pct)}%`;
      $("#bench-prog-texto").textContent = `Executando cenário ${prog.atual}/${prog.total}: ${prog.rotulo || prog.cenario}…`;
      if (!bench.timerProg) {
        bench.timerProg = setInterval(async () => {
          try {
            const st = await api("GET", "/api/benchmarks/status");
            atualizarProgressoBench(st);
            if (!st.em_execucao) {
              clearInterval(bench.timerProg); bench.timerProg = null;
              $("#bench-prog-texto").textContent = `Benchmark finalizado (${st.etapa}).`;
              if (st.ultimo) renderResultadoBenchmark(st.ultimo);
              carregarBenchmarks();
            }
          } catch (e) { clearInterval(bench.timerProg); bench.timerProg = null; }
        }, 700);
      }
    }
  }

  $$("#desemp-abas [role=tab]").forEach((b) => b.addEventListener("click", () => {
    const aba = b.dataset.aba;
    $$("#desemp-abas [role=tab]").forEach((x) => x.setAttribute("aria-selected", String(x === b)));
    $("#painel-desemp-recursos").hidden = aba !== "recursos";
    $("#painel-desemp-benchmarks").hidden = aba !== "benchmarks";
    if (aba === "recursos") carregarRecursos(); else carregarBenchmarks();
  }));
  $("#rec-atualizar").addEventListener("click", carregarRecursos);
  $("#bench-iniciar").addEventListener("click", async (ev) => {
    const r = await acao("POST", "/api/benchmarks/iniciar", { perfil: $("#bench-perfil").value }, { botao: ev.currentTarget });
    if (r) { toast("Benchmark iniciado contra o SIGAA simulado local.", "info"); atualizarProgressoBench(r.execucao); }
  });
  $("#bench-cancelar").addEventListener("click", async () => {
    const r = await acao("POST", "/api/benchmarks/cancelar", {});
    if (r) toast(r.mensagem, "aviso");
  });
  $("#bench-comparar").addEventListener("click", async (ev) => {
    const a = $("#bench-comp-a").value, b = $("#bench-comp-b").value;
    if (!a || !b) return;
    let r;
    try { r = await api("GET", `/api/benchmarks/comparar?a=${encodeURIComponent(a)}&b=${encodeURIComponent(b)}`); } catch (e) { mostrarErro(e); return; }
    const cont = limpar($("#bench-comp-resultado"));
    (r.regressoes || []).forEach((reg) => cont.append(h("p", { class: "alerta alerta-erro" }, `⚠️ Regressão detectada: ${reg}`)));
    cont.append(h("div", { class: "tabela-rolavel" }, h("table", { class: "tabela" },
      h("thead", {}, h("tr", {}, ["Indicador", `${r.a.id} (v${r.a.versao})`, `${r.b.id} (v${r.b.versao})`, "Diferença"].map((c) => h("th", {}, c)))),
      h("tbody", {}, (r.linhas || []).map((ln) => h("tr", {},
        h("td", {}, ln.indicador),
        h("td", { class: "num" }, ln.a === null ? "—" : String(ln.a)),
        h("td", { class: "num" }, ln.b === null ? "—" : String(ln.b)),
        h("td", { class: "num" }, ln.delta_pct === null ? "—" : `${ln.delta_pct > 0 ? "+" : ""}${ln.delta_pct}%${ln.regressao ? " ⚠️" : ""}`),
      ))),
    )));
  });
  $("#bench-apagar").addEventListener("click", async () => {
    if (!await confirmar("Limpar histórico de benchmarks", "Remover todos os registros locais de benchmarks?", "Apagar", true)) return;
    const r = await acao("POST", "/api/benchmarks/apagar", {});
    if (r) { toast(`${r.removidos} registro(s) removido(s).`, "info"); carregarBenchmarks(); }
  });
  $("#bench-exp-json").addEventListener("click", () => baixar("/api/benchmarks/exportar?formato=json", "sigaa_sniper_benchmarks.json"));
  $("#bench-exp-csv").addEventListener("click", () => baixar("/api/benchmarks/exportar?formato=csv", "sigaa_sniper_benchmarks.csv"));
  $("#bench-imprimir").addEventListener("click", () => window.print());

  CARREGADORES.desempenho = () => {
    carregarRecursos();
    carregarBenchmarks();
    if (!bench.timerRec) {
      bench.timerRec = setInterval(() => {
        if (estadoApp.telaAtual === "desempenho" && !$("#painel-desemp-recursos").hidden) carregarRecursos();
      }, 2500);
    }
  };
})();
