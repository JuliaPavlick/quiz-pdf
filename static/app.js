// Tudo fica na memória da página: recarregar ou clicar em "Novo material" apaga as questões e as respostas.
const $ = (id) => document.getElementById(id);
const telas = ["tela-envio", "tela-carregando", "tela-questoes", "tela-resumo"];
const LETRAS = "ABCD";
const MAX_ARQUIVOS = 10;
const MAX_BYTES = 50 * 1024 * 1024;

let questoes = [];   // como vieram do servidor
let respostas = [];  // por questão: null, { marcada } ou { codigo, resultado, acertou }
let atual = 0;
let editor = null;   // CodeMirror (ou textarea) da questão de código aberta
let executando = false;
let geracao = null;      // { controle, gerando, total, novas, avisos, recados, erro } da geração em andamento
let ultimoPedido = null; // arquivos e opções do último envio, para "Gerar mais questões"

function mostrar(tela) {
  telas.forEach((t) => ($(t).hidden = t !== tela));
  $("btn-novo").hidden = tela === "tela-envio";
  window.scrollTo({ top: 0 });
}

function escapar(texto) {
  const div = document.createElement("div");
  div.textContent = texto ?? "";
  return div.innerHTML;
}

function avisar(msg) {
  const el = document.createElement("div");
  el.className = "toast";
  el.textContent = msg;
  $("toasts").appendChild(el);
  setTimeout(() => el.remove(), 5000);
}

// Mostra um valor como o Python escreveria: None, True, False, 'texto', [1, 2], {'a': 1}
function emPython(v) {
  if (v === null || v === undefined) return "None";
  if (v === true) return "True";
  if (v === false) return "False";
  if (typeof v === "string") return "'" + v.replace(/\\/g, "\\\\").replace(/'/g, "\\'").replace(/\n/g, "\\n") + "'";
  if (Array.isArray(v)) return "[" + v.map(emPython).join(", ") + "]";
  if (typeof v === "object") return "{" + Object.entries(v).map(([k, x]) => emPython(k) + ": " + emPython(x)).join(", ") + "}";
  return String(v);
}
const emCodigo = (v) => escapar(emPython(v));

// O modelo às vezes usa **negrito** e `código` no texto: mostra formatado em vez dos símbolos
const formatar = (texto) =>
  escapar(texto).replace(/\*\*(.+?)\*\*/g, "<strong>$1</strong>").replace(/`([^`\n]+)`/g, "<code>$1</code>");

const nomeTipo = (q) => (q.tipo === "assinalar" ? "Assinalar" : q.linguagem === "sql" ? "SQL" : "Python");
const classeTipo = (q) => (q.tipo === "assinalar" ? "assinalar" : "codigo");

// ======================================================================
// 1. Envio
// ======================================================================

let arquivos = [];
const area = $("area-upload");

// Novos arquivos se somam aos já escolhidos; avisa o que ficou de fora e por quê
function adicionar(lista) {
  const ignorados = [];
  for (const f of lista) {
    const ehPdf = f.type === "application/pdf" || f.name.toLowerCase().endsWith(".pdf");
    if (!ehPdf) { ignorados.push(`${f.name} não é PDF`); continue; }
    if (arquivos.some((a) => a.name === f.name && a.size === f.size)) continue;
    if (arquivos.length >= MAX_ARQUIVOS) { ignorados.push(`${f.name}: limite de ${MAX_ARQUIVOS} arquivos`); continue; }
    arquivos.push(f);
  }
  if (ignorados.length) avisar("Ficaram de fora: " + ignorados.join("; "));
  desenharArquivos();
}

function desenharArquivos() {
  const tamanho = (n) => (n < 1024 * 1024 ? `${Math.max(1, Math.round(n / 1024))} KB` : `${(n / 1024 / 1024).toFixed(1)} MB`);
  $("lista-arquivos").innerHTML = arquivos
    .map((f, i) => `<li><span class="icone-pdf">PDF</span><span class="nome" title="${escapar(f.name)}">${escapar(f.name)}</span>
      <small>${tamanho(f.size)}</small><button type="button" title="Remover" aria-label="Remover ${escapar(f.name)}" data-remover="${i}">×</button></li>`)
    .join("");
  $("lista-arquivos").hidden = !arquivos.length;
  $("nome-arquivo").textContent = arquivos.length
    ? "Clique ou arraste para adicionar mais arquivos"
    : "Clique ou arraste seus PDFs aqui";
  const bytes = arquivos.reduce((s, f) => s + f.size, 0);
  $("btn-gerar").disabled = !arquivos.length || bytes > MAX_BYTES;
  $("btn-gerar").textContent = arquivos.length > 1 ? `Gerar questões dos ${arquivos.length} arquivos` : "Gerar questões";
  $("erro-envio").hidden = bytes <= MAX_BYTES;
  if (bytes > MAX_BYTES) $("erro-envio").textContent = "Os arquivos passam de 50 MB no total. Remova algum para continuar.";
}

$("lista-arquivos").addEventListener("click", (e) => {
  const i = e.target.closest("[data-remover]")?.dataset.remover;
  if (i !== undefined) { arquivos.splice(Number(i), 1); desenharArquivos(); }
});
$("arquivo").addEventListener("change", (e) => { adicionar(e.target.files); e.target.value = ""; });
area.addEventListener("dragover", (e) => { e.preventDefault(); area.classList.add("arrastando"); });
area.addEventListener("dragleave", () => area.classList.remove("arrastando"));
area.addEventListener("drop", (e) => {
  e.preventDefault();
  area.classList.remove("arrastando");
  adicionar(e.dataTransfer.files);
});

// Opções
let linguagem = "sql";
const lerTotal = () => Math.max(1, Math.min(20, Math.round(Number($("total").value)) || 1));

function atualizarOpcoes() {
  const total = lerTotal();
  const codigo = Math.round((total * Number($("pct-codigo").value)) / 100);
  $("qtd-assinalar").textContent = total - codigo;
  $("qtd-codigo").textContent = codigo;
  $("barra-a").style.width = `${(100 * (total - codigo)) / total}%`;
  $("barra-c").style.width = `${(100 * codigo) / total}%`;
  $("nome-linguagem").textContent = linguagem === "sql" ? "SQL" : "Python";
  $("menos").disabled = total <= 1;
  $("mais").disabled = total >= 20;
}
$("total").addEventListener("input", atualizarOpcoes);
$("total").addEventListener("change", () => { $("total").value = lerTotal(); atualizarOpcoes(); });
$("menos").addEventListener("click", () => { $("total").value = lerTotal() - 1; atualizarOpcoes(); });
$("mais").addEventListener("click", () => { $("total").value = lerTotal() + 1; atualizarOpcoes(); });
$("pct-codigo").addEventListener("input", atualizarOpcoes);
$("linguagem").addEventListener("click", (e) => {
  const botao = e.target.closest("[data-valor]");
  if (!botao) return;
  linguagem = botao.dataset.valor;
  $("linguagem").querySelectorAll("button").forEach((b) => b.setAttribute("aria-pressed", String(b === botao)));
  atualizarOpcoes();
});
atualizarOpcoes();

function erroEnvio(msg) {
  mostrar("tela-envio");
  $("erro-envio").textContent = msg;
  $("erro-envio").hidden = false;
}

// ======================================================================
// Geração (com as questões aparecendo conforme ficam prontas)
// ======================================================================

$("btn-gerar").addEventListener("click", () => {
  if (!arquivos.length) return;
  ultimoPedido = { arquivos: [...arquivos], total: lerTotal(), pct: $("pct-codigo").value, linguagem };
  questoes = [];
  respostas = [];
  atual = 0;
  gerar(false);
});

$("btn-mais").addEventListener("click", () => {
  if (ultimoPedido && !geracao?.gerando) gerar(true);
});

$("btn-cancelar").addEventListener("click", () => {
  geracao?.controle.abort();
  geracao = null;
  mostrar("tela-envio");
});

// mais = true: acrescenta questões às que já existem, sem sair da tela de questões
async function gerar(mais) {
  const pedido = ultimoPedido;
  const form = new FormData();
  pedido.arquivos.forEach((f) => form.append("pdf", f));
  form.append("total", pedido.total);
  form.append("pct_codigo", pedido.pct);
  form.append("linguagem", pedido.linguagem);
  if (mais) form.append("existentes", JSON.stringify(questoes.map((q) => q.enunciado)));

  geracao?.controle.abort();
  const g = (geracao = { controle: new AbortController(), gerando: true, total: pedido.total, novas: 0, avisos: [], recados: [] });
  const ativa = () => geracao === g;  // false se o usuário cancelou ou começou outra geração

  if (mais) {
    atualizarTelaQuestoes();
  } else {
    mostrar("tela-carregando");
    $("msg-carregando").textContent = pedido.arquivos.length > 1 ? `Lendo ${pedido.arquivos.length} PDFs…` : "Lendo o PDF…";
    $("aviso-carregando").hidden = true;
    $("barra-progresso").style.width = "0";
  }

  // Erro antes da primeira questão: volta para o envio. Depois dela: avisa sem tirar as questões da tela.
  const falhar = (msg) => {
    if (!ativa()) return;
    g.gerando = false;
    if (!questoes.length) return erroEnvio(msg);
    g.erro = msg;
    atualizarTelaQuestoes();
  };

  let resp;
  try {
    resp = await fetch("/api/gerar", { method: "POST", body: form, signal: g.controle.signal });
  } catch {
    return falhar("Não consegui falar com o servidor. Ele ainda está rodando?");
  }
  if (!resp.ok) {
    const corpo = await resp.json().catch(() => ({}));
    return falhar(corpo.erro || `O servidor recusou o pedido (erro ${resp.status}).`);
  }

  const leitor = resp.body.getReader();
  const decodificador = new TextDecoder();
  let resto = "";
  try {
    while (true) {
      const { done, value } = await leitor.read();
      if (done) break;
      if (!ativa()) return;
      resto += decodificador.decode(value, { stream: true });
      const linhas = resto.split("\n");
      resto = linhas.pop();
      for (const l of linhas) {
        if (!l.trim()) continue;
        tratarEvento(JSON.parse(l), g);
        if (g.erro) return falhar(g.erro);
      }
    }
  } catch {
    g.controle.abort();  // para a geração no servidor também
    return falhar("A conexão com o servidor caiu (ou mandou uma resposta inválida) no meio da geração.");
  }

  if (!ativa()) return;
  g.gerando = false;
  if (!questoes.length) return erroEnvio("O modelo não conseguiu gerar nenhuma questão válida com este material. Tente de novo ou envie outro arquivo.");
  atualizarTelaQuestoes();
}

function tratarEvento(ev, g) {
  if (ev.tipo === "lido") {
    g.avisos = ev.avisos || [];
    const lidos = ev.arquivos > 1 ? `${ev.arquivos} PDFs lidos` : "PDF lido";
    $("msg-carregando").textContent = `${lidos} (${Number(ev.caracteres).toLocaleString("pt-BR")} caracteres). Gerando a primeira questão…`;
    if (g.avisos.length) {
      $("aviso-carregando").textContent = "Estes arquivos foram pulados:\n" + g.avisos.join("\n");
      $("aviso-carregando").hidden = false;
    }
  } else if (ev.tipo === "aviso") {
    g.recados.push(ev.mensagem);
    if (!questoes.length) $("msg-carregando").textContent = ev.mensagem;
  } else if (ev.tipo === "questao") {
    g.novas = ev.prontas;
    $("barra-progresso").style.width = `${(100 * ev.prontas) / ev.total}%`;
    if (!ev.questao) {
      if (!questoes.length) $("msg-carregando").textContent = "Uma questão não passou na verificação de qualidade e foi descartada. Tentando outra…";
    } else {
      questoes.push(ev.questao);
      respostas.push(null);
      if (questoes.length === 1) { mostrar("tela-questoes"); desenhar(); return; }
    }
  } else if (ev.tipo === "erro") {
    g.erro = ev.erro;
    return;
  }
  if (questoes.length) atualizarTelaQuestoes();
}

// ======================================================================
// 2. Questões
// ======================================================================

function situacao(i) {
  const r = respostas[i];
  if (!r) return "";
  if (questoes[i].tipo === "assinalar") return r.marcada === questoes[i].correta ? "acertou" : "errou";
  if (!r.resultado) return "";
  return r.acertou ? "acertou" : "errou";
}

const faltamChegar = () => (geracao?.gerando ? Math.max(0, geracao.total - geracao.novas) : 0);

// Atualiza tudo em volta da questão aberta (lista, placar, faixa de status, cabeçalho), sem redesenhar
// a questão em si, para não apagar o que está sendo digitado no editor.
function atualizarTelaQuestoes() {
  const situacoes = questoes.map((_, i) => situacao(i));
  const certas = situacoes.filter((s) => s === "acertou").length;
  const erradas = situacoes.filter((s) => s === "errou").length;
  const total = questoes.length || 1;

  const botoes = questoes.map((q, i) =>
    `<button class="${situacoes[i]} ${i === atual ? "atual" : ""}" data-i="${i}" title="Questão ${i + 1} · ${nomeTipo(q)}"
      aria-label="Questão ${i + 1}, ${nomeTipo(q)}${situacoes[i] ? ", " + situacoes[i] : ""}">${i + 1}<i class="tipo ${classeTipo(q)}"></i></button>`);
  for (let k = 0; k < faltamChegar(); k++)
    botoes.push(`<button class="pendente" disabled title="Sendo gerada">${questoes.length + k + 1}</button>`);
  $("lista-questoes").innerHTML = botoes.join("");

  $("qtd-respondidas").textContent = `${certas + erradas} / ${questoes.length}`;
  $("qtd-acertos").textContent = certas;
  $("prog-ok").style.width = `${(100 * certas) / total}%`;
  $("prog-nok").style.width = `${(100 * erradas) / total}%`;
  $("btn-anterior").disabled = atual === 0;
  $("btn-proxima").disabled = atual >= questoes.length - 1;
  $("btn-mais").hidden = !ultimoPedido || !!geracao?.gerando;
  const numero = document.querySelector("#questao .numero-questao");
  if (numero) numero.textContent = `Questão ${atual + 1} de ${questoes.length + faltamChegar()}`;
  desenharStatus();
}

// Faixa acima da questão: progresso enquanto gera; depois, só os avisos (se houver)
function desenharStatus() {
  const g = geracao;
  const el = $("status-geracao");
  if (!g) { el.hidden = true; return; }
  const recados = [];
  if (g.gerando) recados.push(`<div><span class="spinner-mini"></span>Gerando questões… ${g.novas} de ${g.total} prontas. Pode ir respondendo.</div>`);
  g.recados.forEach((r) => recados.push(`<div>${escapar(r)}</div>`));
  if (g.erro) recados.push(`<div>${escapar(g.erro)}</div>`);
  if (g.avisos.length) recados.push(`<div>Arquivos pulados: ${escapar(g.avisos.join("; "))}</div>`);
  if (!g.gerando && g.novas < g.total)
    recados.push(`<div><strong>Só ${g.novas} de ${g.total} questões passaram na verificação de qualidade.</strong> Use "Gerar mais questões" para tentar de novo, ou envie mais material.</div>`);
  el.innerHTML = recados.join("");
  el.hidden = !recados.length;
}

$("lista-questoes").addEventListener("click", (e) => {
  const i = e.target.closest("[data-i]")?.dataset.i;
  if (i !== undefined) irPara(Number(i));
});
$("btn-anterior").addEventListener("click", () => irPara(atual - 1));
$("btn-proxima").addEventListener("click", () => irPara(atual + 1));

function irPara(i) {
  if (i < 0 || i >= questoes.length) return;
  guardarCodigo();
  atual = i;
  desenhar();
  document.querySelector(".principal").scrollIntoView({ block: "start", behavior: "smooth" });
}

function guardarCodigo() {
  if (editor && questoes[atual]?.tipo === "codigo") {
    respostas[atual] = { ...(respostas[atual] || {}), codigo: lerEditor() };
  }
}

function desenhar() {
  const q = questoes[atual];
  editor = null;
  executando = false;
  const topo = `<div class="topo-questao"><span class="selo ${classeTipo(q)}">${nomeTipo(q)}</span>
    <span class="numero-questao"></span></div>`;
  if (q.tipo === "assinalar") desenharAssinalar(q, topo);
  else desenharCodigo(q, topo);
  atualizarTelaQuestoes();
}

function desenharAssinalar(q, topo) {
  const r = respostas[atual];
  const respondida = r !== null && r !== undefined;
  const botoes = q.alternativas.map((alt, i) => {
    let classe = "";
    if (respondida) classe = i === q.correta ? "certa" : i === r.marcada ? "marcada-errada" : "apagada";
    return `<button class="${classe}" data-alt="${i}" ${respondida ? "disabled" : ""}>
      <span class="letra">${LETRAS[i]}</span><span class="alt-texto">${formatar(alt)}</span></button>`;
  });
  let feedback = "";
  if (respondida) {
    const certo = r.marcada === q.correta;
    feedback = `<div class="feedback ${certo ? "certo" : "errado"}">
      <strong>${certo ? "✓ Você acertou!" : `✗ Não foi dessa vez. A resposta certa é a ${LETRAS[q.correta]}.`}</strong>
      ${q.explicacao ? `<p>${formatar(q.explicacao)}</p>` : ""}</div>`;
  }
  $("questao").innerHTML = `${topo}<p class="enunciado">${formatar(q.enunciado)}</p>
    <div class="alternativas">${botoes.join("")}</div>${feedback}`;
  $("questao").querySelectorAll("[data-alt]").forEach((b) =>
    b.addEventListener("click", () => responder(Number(b.dataset.alt))));
}

function responder(alternativa) {
  const q = questoes[atual];
  if (q?.tipo !== "assinalar" || respostas[atual]) return;
  respostas[atual] = { marcada: alternativa };
  desenhar();
}

function tabelaHtml(colunas, linhas, max = 15) {
  colunas = colunas || [];
  linhas = linhas || [];
  const largura = Math.max(colunas.length, 1);
  const corpo = linhas.slice(0, max)
    .map((l) => `<tr>${l.map((v) => `<td>${v === null ? "<em>NULL</em>" : escapar(String(v))}</td>`).join("")}</tr>`)
    .join("");
  const mais = linhas.length > max ? `<tr><td colspan="${largura}"><em>… mais ${linhas.length - max} linhas</em></td></tr>` : "";
  const vazio = linhas.length ? "" : `<tr><td colspan="${largura}"><em>nenhuma linha</em></td></tr>`;
  return `<table class="dados"><thead><tr>${colunas.map((c) => `<th>${escapar(c)}</th>`).join("")}</tr></thead>
    <tbody>${corpo}${mais}${vazio}</tbody></table>`;
}

function enunciadoCodigo(q) {
  if (q.linguagem === "sql") {
    const tabelas = (q.exemplo_tabelas || [])
      .map((t) => `<div><p class="tabela-nome">${escapar(t.nome)}</p>${tabelaHtml(t.colunas, t.linhas)}</div>`).join("");
    const esperado = q.testes[0].esperado;
    return `<p class="enunciado">${formatar(q.enunciado)}</p>
      <div class="secao"><p class="secao-titulo">Tabelas (SQLite)</p><pre class="esquema">${escapar(q.esquema)}</pre></div>
      <details class="secao" open><summary class="secao-titulo">Dados de exemplo e resultado esperado</summary>
        <div class="tabelas-exemplo">${tabelas}
          <div><p class="tabela-nome destaque">→ resultado esperado</p>${tabelaHtml(esperado.colunas, esperado.linhas)}</div></div>
      </details>`;
  }
  const exemplos = q.testes.slice(0, 2)
    .map((t) => `<li><code>${escapar(q.funcao)}(${emCodigo(t.entrada)})</code> → <code>${emCodigo(t.saida)}</code></li>`)
    .join("");
  return `<p class="enunciado">${formatar(q.enunciado)}</p>
    <div class="secao"><p class="secao-titulo">Exemplos</p><ul class="exemplos">${exemplos}</ul></div>`;
}

function desenharCodigo(q, topo) {
  const r = respostas[atual] || {};
  const arquivo = q.linguagem === "sql" ? "consulta.sql" : "solucao.py";
  $("questao").innerHTML = `${topo}${enunciadoCodigo(q)}
    <div class="editor-caixa">
      <div class="editor-barra"><span>${arquivo} · ${q.testes.length} casos de teste</span>
        <button id="btn-executar" class="btn-primario">▶ Executar testes <kbd>Ctrl+Enter</kbd></button></div>
      <div id="lugar-editor"></div>
    </div>
    <div id="resultado-codigo"></div>`;

  const inicial = r.codigo ?? q.modelo_codigo;
  if (window.CodeMirror) {
    editor = CodeMirror($("lugar-editor"), {
      value: inicial, mode: q.linguagem === "sql" ? "text/x-sqlite" : "python",
      lineNumbers: true, indentUnit: 4, tabSize: 4,
      extraKeys: { Tab: (cm) => cm.replaceSelection("    "), "Ctrl-Enter": executarCodigo, "Cmd-Enter": executarCodigo },
    });
    editor.setCursor(editor.lineCount(), 0);
  } else {
    // Sem internet para carregar o editor: usa uma caixa de texto simples
    const ta = document.createElement("textarea");
    ta.className = "editor";
    ta.value = inicial;
    ta.spellcheck = false;
    ta.addEventListener("keydown", (e) => {
      if (e.key === "Tab") { e.preventDefault(); ta.setRangeText("    ", ta.selectionStart, ta.selectionEnd, "end"); }
      if (e.key === "Enter" && (e.ctrlKey || e.metaKey)) { e.preventDefault(); executarCodigo(); }
    });
    $("lugar-editor").appendChild(ta);
    editor = ta;
  }
  $("btn-executar").addEventListener("click", executarCodigo);
  if (r.resultado) desenharResultado(r.resultado);
}

const lerEditor = () => (editor.getValue ? editor.getValue() : editor.value);

async function executarCodigo() {
  if (executando || !editor) return;  // evita execuções em paralelo (clique duplo ou Ctrl+Enter repetido)
  const q = questoes[atual];
  const i = atual;
  const lista = respostas;  // se o usuário recomeçar com outro material, o resultado é descartado
  const codigo = lerEditor();
  executando = true;
  $("btn-executar").disabled = true;
  $("resultado-codigo").innerHTML = `<p class="executando"><span class="spinner-mini"></span>Executando os testes…</p>`;
  let resultado;
  try {
    const resp = await fetch("/api/executar", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ codigo, linguagem: q.linguagem, funcao: q.funcao, esquema: q.esquema, testes: q.testes }),
    });
    resultado = await resp.json().catch(() => ({}));
    if (!resp.ok || !Array.isArray(resultado.resultados)) throw new Error(resultado.erro || `erro ${resp.status}`);
  } catch (e) {
    if (atual === i && editor) {
      executando = false;
      $("btn-executar").disabled = false;
      $("resultado-codigo").innerHTML = `<p class="erro">Não foi possível executar: ${escapar(e.message || "servidor fora do ar")}</p>`;
    }
    return;
  }
  if (respostas !== lista) return;
  const passou = resultado.resultados.length > 0 && resultado.resultados.every((t) => t.passou);
  // Depois de acertar uma vez, a questão continua contando como certa. O código guardado ao trocar de
  // questão (mais novo que o executado) é mantido.
  respostas[i] = { codigo, ...(respostas[i] || {}), resultado, acertou: passou || !!respostas[i]?.acertou };
  if (atual === i && editor) {
    executando = false;
    $("btn-executar").disabled = false;
    desenharResultado(resultado);
    atualizarTelaQuestoes();
  }
}

function cabecalhoResultado(res, extra) {
  const passaram = res.resultados.filter((t) => t.passou).length;
  const todos = passaram === res.resultados.length;
  const pontos = res.resultados.map((t) => `<i class="${t.passou ? "ok" : ""}"></i>`).join("");
  return `${res.erro ? `<p class="erro">${escapar(res.erro)}</p>` : ""}
    <div class="resumo-testes ${todos ? "certo" : "errado"}">
      <strong>${todos ? "✓ Todos os testes passaram!" : `${passaram} de ${res.resultados.length} testes passaram`}</strong>
      <div class="pontos-testes">${pontos}</div>
      ${extra ? `<span>${extra}</span>` : ""}
    </div>`;
}

function desenharResultado(res) {
  const q = questoes[atual];
  if (q.linguagem === "sql") return desenharResultadoSql(res, q);
  const linhas = res.resultados.map((t) => `
    <tr class="${t.passou ? "passou" : "falhou"}">
      <td>${t.passou ? "✓ Passou" : "✗ Falhou"}</td>
      <td><code>${escapar(q.funcao)}(${emCodigo(t.entrada)})</code></td>
      <td><code>${emCodigo(t.esperado)}</code></td>
      <td>${t.erro ? `<code>${escapar(t.erro)}</code>` : `<code>${emCodigo(t.obtido)}</code>`}</td>
    </tr>`).join("");
  $("resultado-codigo").innerHTML = `${cabecalhoResultado(res)}
    <div style="overflow-x:auto"><table class="testes"><thead><tr><th></th><th>Chamada</th><th>Esperado</th><th>Obtido</th></tr></thead><tbody>${linhas}</tbody></table></div>
    ${res.prints ? `<p class="secao-titulo">Saída dos seus print()</p><pre class="prints">${escapar(res.prints)}</pre>` : ""}`;
}

function desenharResultadoSql(res, q) {
  const ordem = q.testes[0]?.ordenado ? " e a ordem das linhas" : "";
  const casos = res.resultados.map((t, n) => {
    let detalhe = t.erro ? `<p class="erro">${escapar(t.erro)}</p>` : "";
    const obtido = t.obtido ? tabelaHtml(t.obtido.colunas, t.obtido.linhas) : "<em>—</em>";
    detalhe += `<div class="comparacao">
      <div><p class="tabela-nome">esperado</p>${tabelaHtml(t.esperado?.colunas, t.esperado?.linhas)}</div>
      <div><p class="tabela-nome">sua consulta</p>${obtido}</div></div>`;
    // Os casos que falharam já abrem mostrando a comparação
    return `<details class="caso ${t.passou ? "passou" : "falhou"}" ${t.passou ? "" : "open"}>
      <summary><span class="estado">${t.passou ? "✓ Passou" : "✗ Falhou"}</span> · conjunto de dados ${n + 1}</summary>${detalhe}</details>`;
  }).join("");
  $("resultado-codigo").innerHTML = cabecalhoResultado(res,
    `Cada teste roda sua consulta com dados diferentes nas mesmas tabelas. Os nomes das colunas não importam, só os valores${ordem}.`) + casos;
}

// Atalhos: A–D (ou 1–4) respondem, ← → navegam. Não valem enquanto se digita no editor ou num campo.
document.addEventListener("keydown", (e) => {
  if ($("tela-questoes").hidden || e.ctrlKey || e.metaKey || e.altKey) return;
  if (e.target.closest("input, textarea, select, .CodeMirror")) return;
  if (e.key === "ArrowLeft") { irPara(atual - 1); e.preventDefault(); }
  else if (e.key === "ArrowRight") { irPara(atual + 1); e.preventDefault(); }
  else {
    const i = "abcd".indexOf(e.key.toLowerCase()) >= 0 ? "abcd".indexOf(e.key.toLowerCase()) : "1234".indexOf(e.key);
    if (i >= 0 && questoes[atual]?.alternativas?.[i] !== undefined) responder(i);
  }
});

// ======================================================================
// 3. Resumo
// ======================================================================

$("btn-resumo").addEventListener("click", () => {
  guardarCodigo();
  const porTipo = {};
  questoes.forEach((q, i) => {
    const nome = nomeTipo(q);
    porTipo[nome] ??= { total: 0, certas: 0, classe: classeTipo(q) };
    porTipo[nome].total++;
    if (situacao(i) === "acertou") porTipo[nome].certas++;
  });
  const certas = questoes.filter((_, i) => situacao(i) === "acertou").length;
  const sem = questoes.filter((_, i) => !situacao(i)).length;
  const pct = questoes.length ? Math.round((100 * certas) / questoes.length) : 0;
  const primeiraErrada = questoes.findIndex((_, i) => situacao(i) === "errou");
  const primeiraSem = questoes.findIndex((_, i) => !situacao(i));

  const itens = questoes.map((q, i) => {
    const s = situacao(i);
    return `<li data-i="${i}"><span class="icone ${s}">${s === "acertou" ? "✓" : s === "errou" ? "✗" : i + 1}</span>
      <span class="texto">${escapar(q.enunciado)}</span><span class="selo ${classeTipo(q)}">${nomeTipo(q)}</span></li>`;
  }).join("");

  $("tela-resumo").innerHTML = `<h2>Resumo</h2>
    ${geracao?.gerando ? `<p class="aviso">Ainda estou gerando questões. O resumo conta só as ${questoes.length} já prontas.</p>` : ""}
    <div class="resumo-topo">
      <div class="anel" style="--p:${pct}"><div><b>${certas}/${questoes.length}</b><small>${pct}% de acertos</small></div></div>
      <div class="resumo-numeros">
        ${Object.entries(porTipo).map(([nome, t]) =>
          `<div class="linha"><i class="ponto ${t.classe}"></i>${nome}: <b>${t.certas} de ${t.total}</b></div>`).join("")}
        ${sem ? `<div class="linha">Sem resposta: <b>${sem}</b></div>` : ""}
      </div>
    </div>
    <ul class="resumo-lista">${itens}</ul>
    <div class="botoes-resumo">
      <button class="btn-secundario" data-acao="voltar">← Voltar às questões</button>
      ${primeiraErrada >= 0 ? `<button class="btn-secundario" data-acao="erradas">Revisar as erradas</button>` : ""}
      ${primeiraSem >= 0 ? `<button class="btn-secundario" data-acao="pendentes">Responder as pendentes</button>` : ""}
      ${ultimoPedido && !geracao?.gerando ? `<button class="btn-primario" data-acao="mais">+ Gerar mais questões</button>` : ""}
    </div>`;
  mostrar("tela-resumo");

  const abrir = (i) => { mostrar("tela-questoes"); atual = i; desenhar(); };
  $("tela-resumo").querySelectorAll("[data-i]").forEach((li) => li.addEventListener("click", () => abrir(Number(li.dataset.i))));
  $("tela-resumo").querySelector(".botoes-resumo").addEventListener("click", (e) => {
    const acao = e.target.closest("[data-acao]")?.dataset.acao;
    if (acao === "voltar") abrir(atual);
    if (acao === "erradas") abrir(primeiraErrada);
    if (acao === "pendentes") abrir(primeiraSem);
    if (acao === "mais") { abrir(atual); gerar(true); }
  });
});

// ======================================================================
// Recomeçar
// ======================================================================

$("btn-novo").addEventListener("click", () => {
  const algoFeito = respostas.some(Boolean) || geracao?.gerando;
  if (algoFeito && !confirm("Começar de novo com outro material? As questões e respostas atuais serão apagadas.")) return;
  geracao?.controle.abort();
  geracao = null;
  questoes = [];
  respostas = [];
  editor = null;
  arquivos = [];
  desenharArquivos();
  $("erro-envio").hidden = true;
  mostrar("tela-envio");
});
