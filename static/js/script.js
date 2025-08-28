// script.js - Versão completa e funcional

// Variáveis globais
let conversaIdAtual = null;
let ultimoEnvio = 0;
const INTERVALO_MINIMO = 120000; // 2 minutos entre mensagens
let tentativasConsecutivas = 0;
let temaAtual = localStorage.getItem('tema') || 'claro';

// Inicialização quando a página carrega
document.addEventListener("DOMContentLoaded", function() {
    inicializar();
    configurarEventListeners();
    aplicarTema();
    carregarHistorico();
    adicionarIndicadorTempo();
    mostrarPopupBemVindo();
});

// Função principal de inicialização
function inicializar() {
    console.log('Inicializando aplicação...');
    
    // Configurar tema
    const botaoTema = document.getElementById('theme-toggle');
    if (botaoTema) {
        botaoTema.addEventListener('click', alternarTema);
    }
    
    // Aplicar tema salvo
    aplicarTema();
}

// Event listeners
function configurarEventListeners() {
    // Input de mensagem
    const userInput = document.getElementById("user-input");
    if (userInput) {
        userInput.addEventListener("keydown", function(event) {
            if (event.key === "Enter" && !event.shiftKey) {
                event.preventDefault();
                enviarMensagem();
            }
        });
    }
    
    // Botão enviar
    const botaoEnviar = document.querySelector('footer button');
    if (botaoEnviar) {
        botaoEnviar.addEventListener('click', enviarMensagem);
    }
    
    // Upload de arquivo
    const fileInput = document.getElementById("file-input");
    if (fileInput) {
        fileInput.addEventListener("change", mostrarNomeArquivo);
    }
    
    // Botões de funcionalidades
    configurarBotoesFuncionalidades();
    
    // Nova conversa
    const botaoNovaConversa = document.getElementById('nova-conversa');
    if (botaoNovaConversa) {
        botaoNovaConversa.addEventListener('click', novaConversa);
    }
}

// Configurar botões das funcionalidades principais
function configurarBotoesFuncionalidades() {
    const botoes = [
        { id: 'btn-plano-estudos', funcao: carregarPlanoEstudos },
        { id: 'btn-relatorio-mensal', funcao: carregarRelatorioMensal },
        { id: 'btn-dicas-tempo', funcao: carregarDicasTempo },
        { id: 'btn-exportar-pdf', funcao: mostrarOpcoesExportarPDF }
    ];
    
    botoes.forEach(botao => {
        const elemento = document.getElementById(botao.id);
        if (elemento) {
            elemento.addEventListener('click', botao.funcao);
        }
    });
}

// Controle de rate limiting
function podeEnviarMensagem() {
    const agora = Date.now();
    const tempoEspera = agora - ultimoEnvio;
    
    if (tempoEspera < INTERVALO_MINIMO) {
        const restante = Math.ceil((INTERVALO_MINIMO - tempoEspera) / 1000);
        mostrarNotificacao(
            `Aguarde ${Math.floor(restante/60)}:${(restante%60).toString().padStart(2, '0')} antes de enviar outra mensagem`, 
            'warning'
        );
        return false;
    }
    
    return true;
}

// Função principal para enviar mensagem
async function enviarMensagem() {
    const input = document.getElementById("user-input");
    const fileInput = document.getElementById("file-input");
    const message = input.value.trim();
    const file = fileInput.files[0];
    const chatBox = document.getElementById("chat-box");

    if (!message && !file) {
        mostrarNotificacao('Digite uma mensagem ou selecione um arquivo', 'warning');
        return;
    }

    if (message && !podeEnviarMensagem()) {
        return;
    }

    const enviarBtn = document.querySelector('footer button');
    const originalText = enviarBtn.textContent;
    
    desabilitarInterface(true);
    enviarBtn.textContent = 'Enviando...';

    try {
        if (message) {
            await processarMensagem(message, chatBox);
        }
        
        if (file) {
            await processarArquivo(file, chatBox);
        }
        
        // Limpar inputs
        input.value = "";
        if (fileInput.files.length > 0) {
            fileInput.value = "";
            document.getElementById("file-name").textContent = "Nenhum arquivo escolhido";
        }
        
        tentativasConsecutivas = 0;
        
    } catch (error) {
        console.error('Erro ao enviar:', error);
        tentativasConsecutivas++;
        mostrarNotificacao('Erro ao enviar mensagem. Tente novamente.', 'error');
    } finally {
        desabilitarInterface(false);
        enviarBtn.textContent = originalText;
        chatBox.scrollTop = chatBox.scrollHeight;
    }
}

// Processar mensagem de texto
async function processarMensagem(message, chatBox) {
    // Adicionar mensagem do usuário
    adicionarMensagemAoChat('usuario', message, chatBox);
    
    // Criar div para resposta do bot
    const botDiv = adicionarMensagemAoChat('bot', '<div class="loading-dots">Pensando<span class="dots"></span></div>', chatBox);
    
    ultimoEnvio = Date.now();

    try {
        const controller = new AbortController();
        const timeoutId = setTimeout(() => controller.abort(), 90000);

        const response = await fetch("/chat", {
            method: "POST",
            headers: { 
                "Content-Type": "application/json",
                "Accept": "application/json"
            },
            body: JSON.stringify({ 
                message: message, 
                conversation_id: conversaIdAtual 
            }),
            signal: controller.signal
        });

        clearTimeout(timeoutId);

        if (!response.ok) {
            throw new Error(`Erro HTTP: ${response.status}`);
        }

        const data = await response.json();
        
        if (data.error) {
            throw new Error(data.error);
        }
        
        // Atualizar conversa atual
        if (data.conversation_id) {
            conversaIdAtual = data.conversation_id;
        }
        
        // Atualizar resposta do bot
        botDiv.querySelector('.mensagem-conteudo').innerHTML = data.response;
        
    } catch (error) {
        console.error("Erro ao enviar mensagem:", error);
        
        let mensagemErro = "Erro temporário. ";
        if (error.name === 'AbortError') {
            mensagemErro = "Tempo limite excedido. ";
        } else if (error.message.includes('429')) {
            mensagemErro = "Sistema ocupado. Aguarde 2 minutos. ";
        }
        
        botDiv.querySelector('.mensagem-conteudo').innerHTML = 
            `<div class="error-message">${mensagemErro}Tente novamente.</div>`;
    }
}

// Processar arquivo
async function processarArquivo(file, chatBox) {
    if (file.size > 10 * 1024 * 1024) {
        mostrarNotificacao('Arquivo muito grande. Máximo 10MB.', 'error');
        return;
    }
    
    adicionarMensagemAoChat('usuario', `[Arquivo enviado: ${file.name}]`, chatBox);
    
    const botDiv = adicionarMensagemAoChat('bot', '<div class="loading-dots">Processando arquivo<span class="dots"></span></div>', chatBox);

    try {
        const formData = new FormData();
        formData.append("file", file);

        const controller = new AbortController();
        const timeoutId = setTimeout(() => controller.abort(), 120000);

        const response = await fetch("/upload", {
            method: "POST",
            body: formData,
            signal: controller.signal
        });

        clearTimeout(timeoutId);

        if (!response.ok) {
            throw new Error(`Erro HTTP: ${response.status}`);
        }

        const data = await response.json();
        
        if (data.error) {
            throw new Error(data.error);
        }
        
        botDiv.querySelector('.mensagem-conteudo').innerHTML = data.response;
        
    } catch (error) {
        console.error("Erro no upload:", error);
        let mensagemErro = "Erro ao processar arquivo. ";
        
        if (error.name === 'AbortError') {
            mensagemErro += "Arquivo muito grande ou processamento demorado.";
        }
        
        botDiv.querySelector('.mensagem-conteudo').innerHTML = 
            `<div class="error-message">${mensagemErro}</div>`;
    }
}

// Adicionar mensagem ao chat
function adicionarMensagemAoChat(tipo, conteudo, chatBox) {
    const div = document.createElement("div");
    div.className = `mensagem ${tipo}`;
    
    const rotulo = tipo === 'usuario' ? 'Você' : 'Assistente';
    div.innerHTML = `
        <div class="mensagem-header">
            <strong>${rotulo}:</strong>
            <span class="mensagem-tempo">${new Date().toLocaleTimeString('pt-BR', {hour: '2-digit', minute: '2-digit'})}</span>
        </div>
        <div class="mensagem-conteudo">${conteudo}</div>
    `;
    
    chatBox.appendChild(div);
    chatBox.scrollTop = chatBox.scrollHeight;
    
    return div;
}

// Sistema de temas
function alternarTema() {
    temaAtual = temaAtual === 'claro' ? 'escuro' : 'claro';
    localStorage.setItem('tema', temaAtual);
    aplicarTema();
    mostrarNotificacao(`Tema ${temaAtual} aplicado`, 'success', 2000);
}

function aplicarTema() {
    document.body.className = `tema-${temaAtual}`;
    
    const botaoTema = document.getElementById('theme-toggle');
    if (botaoTema) {
        botaoTema.textContent = temaAtual === 'claro' ? '🌙' : '☀️';
        botaoTema.title = `Alternar para tema ${temaAtual === 'claro' ? 'escuro' : 'claro'}`;
    }
}

// Funcionalidade: Plano de Estudos
async function carregarPlanoEstudos() {
    const chatBox = document.getElementById("chat-box");
    const botDiv = adicionarMensagemAoChat('bot', '<div class="loading-dots">Gerando plano de estudos<span class="dots"></span></div>', chatBox);
    
    try {
        const response = await fetch("/plano-estudos", {
            method: "GET",
            headers: { "Accept": "application/json" }
        });
        
        if (!response.ok) {
            throw new Error(`Erro HTTP: ${response.status}`);
        }
        
        const data = await response.json();
        
        const conteudo = `
            <div class="funcionalidade-resposta">
                <h3>📚 Seu Plano de Estudos Personalizado</h3>
                <div class="plano-conteudo">${data.plano}</div>
                <div class="metadata">
                    <small>Total de interações: ${data.metadata.total_interacoes} | 
                    Última atualização: ${data.metadata.ultima_atualizacao}</small>
                </div>
                <div class="acoes-plano">
                    <button onclick="exportarPDF('plano', '${data.plano.replace(/'/g, "\\'")}', 'Plano de Estudos')" class="btn-export">
                        📄 Exportar PDF
                    </button>
                </div>
            </div>
        `;
        
        botDiv.querySelector('.mensagem-conteudo').innerHTML = conteudo;
        
    } catch (error) {
        console.error("Erro ao carregar plano:", error);
        botDiv.querySelector('.mensagem-conteudo').innerHTML = 
            '<div class="error-message">Erro ao carregar plano de estudos. Tente novamente.</div>';
    }
}

// Funcionalidade: Relatório Mensal
async function carregarRelatorioMensal() {
    const chatBox = document.getElementById("chat-box");
    const botDiv = adicionarMensagemAoChat('bot', '<div class="loading-dots">Gerando relatório mensal<span class="dots"></span></div>', chatBox);
    
    try {
        const response = await fetch("/relatorio-mensal", {
            method: "GET",
            headers: { "Accept": "application/json" }
        });
        
        if (!response.ok) {
            throw new Error(`Erro HTTP: ${response.status}`);
        }
        
        const data = await response.json();
        
        const conteudo = `
            <div class="funcionalidade-resposta">
                <h3>📊 Relatório Mensal de Progresso</h3>
                <div class="relatorio-conteudo">${data.relatorio}</div>
                <div class="metadata">
                    <small>Período: ${data.periodo} | 
                    Total de interações: ${data.total_interacoes}</small>
                </div>
                <div class="acoes-relatorio">
                    <button onclick="exportarPDF('relatorio', '${data.relatorio.replace(/'/g, "\\'")}', 'Relatório Mensal')" class="btn-export">
                        📄 Exportar PDF
                    </button>
                </div>
            </div>
        `;
        
        botDiv.querySelector('.mensagem-conteudo').innerHTML = conteudo;
        
    } catch (error) {
        console.error("Erro ao carregar relatório:", error);
        botDiv.querySelector('.mensagem-conteudo').innerHTML = 
            '<div class="error-message">Erro ao carregar relatório mensal. Tente novamente.</div>';
    }
}

// Funcionalidade: Dicas de Tempo
async function carregarDicasTempo() {
    const chatBox = document.getElementById("chat-box");
    const botDiv = adicionarMensagemAoChat('bot', '<div class="loading-dots">Carregando dicas de organização<span class="dots"></span></div>', chatBox);
    
    try {
        const response = await fetch("/dicas-tempo", {
            method: "GET",
            headers: { "Accept": "application/json" }
        });
        
        if (!response.ok) {
            throw new Error(`Erro HTTP: ${response.status}`);
        }
        
        const data = await response.json();
        
        const conteudo = `
            <div class="funcionalidade-resposta">
                <h3>⏰ Dicas de Organização do Tempo</h3>
                <div class="dicas-conteudo">${data.dicas}</div>
            </div>
        `;
        
        botDiv.querySelector('.mensagem-conteudo').innerHTML = conteudo;
        
    } catch (error) {
        console.error("Erro ao carregar dicas:", error);
        botDiv.querySelector('.mensagem-conteudo').innerHTML = 
            '<div class="error-message">Erro ao carregar dicas de tempo. Tente novamente.</div>';
    }
}

// Funcionalidade: Exportar PDF
function mostrarOpcoesExportarPDF() {
    const modal = criarModal('Exportar PDF', `
        <p>Escolha o que deseja exportar:</p>
        <div class="opcoes-export">
            <button onclick="exportarDados('plano')" class="btn-opcao">📚 Plano de Estudos</button>
            <button onclick="exportarDados('relatorio')" class="btn-opcao">📊 Relatório Mensal</button>
        </div>
    `);
    
    document.body.appendChild(modal);
}

async function exportarDados(tipo) {
    fecharModal();
    
    try {
        // Buscar dados primeiro
        const endpoint = tipo === 'plano' ? '/plano-estudos' : '/relatorio-mensal';
        const response = await fetch(endpoint);
        const data = await response.json();
        
        const conteudo = tipo === 'plano' ? data.plano : data.relatorio;
        const titulo = tipo === 'plano' ? 'Plano de Estudos' : 'Relatório Mensal';
        
        exportarPDF(tipo, conteudo, titulo);
        
    } catch (error) {
        console.error('Erro ao buscar dados:', error);
        mostrarNotificacao('Erro ao buscar dados para exportação', 'error');
    }
}

async function exportarPDF(tipo, conteudo, titulo) {
    try {
        mostrarNotificacao('Gerando PDF...', 'info');
        
        const response = await fetch("/exportar-pdf", {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({
                tipo: tipo,
                conteudo: conteudo,
                titulo: titulo
            })
        });
        
        if (!response.ok) {
            throw new Error(`Erro HTTP: ${response.status}`);
        }
        
        const data = await response.json();
        
        if (data.success) {
            // Criar link de download
            const link = document.createElement('a');
            link.href = 'data:application/pdf;base64,' + data.pdf;
            link.download = data.filename;
            link.click();
            
            mostrarNotificacao('PDF exportado com sucesso!', 'success');
        } else {
            throw new Error(data.error || 'Erro ao gerar PDF');
        }
        
    } catch (error) {
        console.error('Erro ao exportar PDF:', error);
        mostrarNotificacao('Erro ao exportar PDF. Tente novamente.', 'error');
    }
}

// Nova conversa
async function novaConversa() {
    try {
        const response = await fetch("/nova-conversa", {
            method: "POST",
            headers: { "Content-Type": "application/json" }
        });
        
        if (!response.ok) {
            throw new Error(`Erro HTTP: ${response.status}`);
        }
        
        const data = await response.json();
        conversaIdAtual = data.conversa_id;
        
        // Limpar chat
        const chatBox = document.getElementById("chat-box");
        if (chatBox) {
            chatBox.innerHTML = '<div class="mensagem-boas-vindas">Nova conversa iniciada! Como posso ajudar você hoje?</div>';
        }
        
        // Atualizar histórico
        carregarHistorico();
        
        mostrarNotificacao('Nova conversa iniciada', 'success', 2000);
        
    } catch (error) {
        console.error('Erro ao criar nova conversa:', error);
        mostrarNotificacao('Erro ao criar nova conversa', 'error');
    }
}

// Carregar histórico de conversas
async function carregarHistorico() {
    try {
        const response = await fetch("/historico");
        
        if (!response.ok) {
            throw new Error(`Erro HTTP: ${response.status}`);
        }
        
        const conversas = await response.json();
        
        const historicoDiv = document.getElementById("historico-conversas");
        if (historicoDiv && conversas.length > 0) {
            historicoDiv.innerHTML = '<h3>Conversas Anteriores:</h3>' +
                conversas.slice(0, 5).map(conv => 
                    `<div class="conversa-item" onclick="carregarConversa(${conv.id})">
                        <span>${conv.title}</span>
                        <small>${conv.created_at}</small>
                    </div>`
                ).join('');
        }
        
    } catch (error) {
        console.error('Erro ao carregar histórico:', error);
    }
}

// Carregar conversa específica
async function carregarConversa(conversaId) {
    try {
        const response = await fetch(`/mensagens/${conversaId}`);
        
        if (!response.ok) {
            throw new Error(`Erro HTTP: ${response.status}`);
        }
        
        const mensagens = await response.json();
        const chatBox = document.getElementById("chat-box");
        
        chatBox.innerHTML = '';
        
        mensagens.forEach(msg => {
            adicionarMensagemAoChat('usuario', msg.usuario, chatBox);
            adicionarMensagemAoChat('bot', msg.assistente, chatBox);
        });
        
        conversaIdAtual = conversaId;
        mostrarNotificacao('Conversa carregada', 'success', 2000);
        
    } catch (error) {
        console.error('Erro ao carregar conversa:', error);
        mostrarNotificacao('Erro ao carregar conversa', 'error');
    }
}

// Utilitários
function mostrarNomeArquivo() {
    const fileInput = document.getElementById("file-input");
    const fileName = document.getElementById("file-name");
    
    if (fileInput.files.length > 0) {
        const file = fileInput.files[0];
        fileName.textContent = `${file.name} (${(file.size / 1024 / 1024).toFixed(2)} MB)`;
    } else {
        fileName.textContent = "Nenhum arquivo escolhido";
    }
}

function desabilitarInterface(desabilitar) {
    const input = document.getElementById("user-input");
    const botaoEnviar = document.querySelector('footer button');
    const fileInput = document.getElementById("file-input");
    
    if (input) input.disabled = desabilitar;
    if (botaoEnviar) botaoEnviar.disabled = desabilitar;
    if (fileInput) fileInput.disabled = desabilitar;
}

function escapeHtml(text) {
    const div = document.createElement('div');
    div.textContent = text;
    return div.innerHTML;
}

// Sistema de notificações
function mostrarNotificacao(message, type = 'info', duration = 5000) {
    const existingNotification = document.querySelector('.notification');
    if (existingNotification) {
        existingNotification.remove();
    }

    const notification = document.createElement('div');
    notification.className = `notification notification-${type}`;
    
    const icons = {
        'success': '✅',
        'error': '❌',
        'warning': '⚠️',
        'info': 'ℹ️'
    };
    
    notification.innerHTML = `
        <span>${icons[type] || icons.info} ${message}</span>
        <button onclick="this.parentElement.remove()" class="notification-close">&times;</button>
    `;
    
    document.body.appendChild(notification);
    
    setTimeout(() => {
        if (notification && notification.parentElement) {
            notification.classList.add('fade-out');
            setTimeout(() => notification.remove(), 300);
        }
    }, type === 'error' ? duration * 2 : duration);
}

// Indicador de tempo para rate limiting
function adicionarIndicadorTempo() {
    const footer = document.querySelector('footer');
    if (!footer) return;
    
    const indicador = document.createElement('div');
    indicador.id = 'rate-limit-indicator';
    indicador.className = 'rate-limit-indicator';
    footer.appendChild(indicador);
    
    setInterval(() => {
        const agora = Date.now();
        const tempoEspera = agora - ultimoEnvio;
        const restante = Math.max(0, INTERVALO_MINIMO - tempoEspera);
        
        if (restante > 0) {
            const minutos = Math.floor(restante / 60000);
            const segundos = Math.floor((restante % 60000) / 1000);
            indicador.textContent = `Próxima mensagem em: ${minutos}:${segundos.toString().padStart(2, '0')}`;
            indicador.style.display = 'block';
        } else {
            indicador.style.display = 'none';
        }
    }, 1000);
}

// Sistema de modais
function criarModal(titulo, conteudo) {
    const modal = document.createElement('div');
    modal.className = 'modal-overlay';
    modal.innerHTML = `
        <div class="modal-content">
            <div class="modal-header">
                <h3>${titulo}</h3>
                <button onclick="fecharModal()" class="modal-close">&times;</button>
            </div>
            <div class="modal-body">
                ${conteudo}
            </div>
        </div>
    `;
    
    return modal;
}

function fecharModal() {
    const modal = document.querySelector('.modal-overlay');
    if (modal) {
        modal.remove();
    }
}

// Popup de boas-vindas
function mostrarPopupBemVindo() {
    if (sessionStorage.getItem('popupMostrado')) {
        return;
    }

    const popup = criarModal('Chat TEA - Instruções', `
        <div class="popup-instrucoes">
            <p><strong>Para melhor experiência:</strong></p>
            <ul>
                <li>⏱️ <strong>Aguarde 2 minutos</strong> entre mensagens</li>
                <li>🎯 <strong>Seja específico</strong> nas perguntas</li>
                <li>📝 <strong>Uma pergunta por vez</strong> funciona melhor</li>
                <li>📎 <strong>Arquivos até 10MB</strong> são aceitos</li>
            </ul>
            <p><em>Use os botões na barra lateral para acessar funcionalidades especiais!</em></p>
            <button onclick="fecharPopupBemVindo()" class="btn-entendi">Entendi!</button>
        </div>
    `);

    document.body.appendChild(popup);
    sessionStorage.setItem('popupMostrado', 'true');
}

function fecharPopupBemVindo() {
    fecharModal();
}