# -*- coding: utf-8 -*-
from flask import Flask, request, jsonify, render_template, redirect
from together import Together
from flask_cors import CORS
from werkzeug.utils import secure_filename
from flask_login import LoginManager, login_user, login_required, logout_user, current_user
from werkzeug.security import generate_password_hash, check_password_hash
from dotenv import load_dotenv
import re, json, time
import os
import PyPDF2
import docx
import pandas as pd
from datetime import datetime, timedelta
from models import db, User, Message, Conversation
from markdown import markdown as md_to_html

# Novos imports para PPTX e imagens
from pptx import Presentation
from PIL import Image
import pytesseract
import platform

# Configuração do Tesseract - detecta sistema operacional
if platform.system() == "Windows":
    pytesseract.pytesseract.tesseract_cmd = r'C:\Program Files\Tesseract-OCR\tesseract.exe'
# Linux/Mac geralmente tem tesseract no PATH

# Carregar variáveis de ambiente
load_dotenv()

# Caminho base do projeto
basedir = os.path.abspath(os.path.dirname(__file__))

# Garante que a pasta instance exista
instance_path = os.path.join(basedir, 'instance')
os.makedirs(instance_path, exist_ok=True)

# Inicialização do Flask
app = Flask(__name__, static_folder="static", template_folder="Templates", instance_path=instance_path)

# Configurações
app.config['SQLALCHEMY_DATABASE_URI'] = f"sqlite:///{os.path.join(instance_path, 'db.sqlite3')}"
app.config['SECRET_KEY'] = os.getenv("SECRET_KEY", "chave-padrao")
db.init_app(app)
CORS(app)

# Login
login_manager = LoginManager()
login_manager.login_view = 'login_page'
login_manager.init_app(app)

@login_manager.user_loader
def load_user(user_id):
    return User.query.get(int(user_id))

# Cliente da IA
client = Together(api_key=os.getenv("TOGETHER_API_KEY"))

# Imports para PDF
from reportlab.lib.pagesizes import letter, A4
from reportlab.platypus import SimpleDocTemplate, Paragraph, Spacer
from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle
from reportlab.lib.enums import TA_JUSTIFY, TA_CENTER
from io import BytesIO
import base64
import random

# PROMPT ULTRA SIMPLES PARA MÁXIMA COMPATIBILIDADE
PROMPT_CHAT = """Você é um assistente educacional para pessoas com TEA. Responda de forma clara e útil sobre: {pergunta}"""

# Cache simples para reduzir chamadas à API
response_cache = {}
cache_timeout = 300  # 5 minutos

def call_llm_one_shot(pergunta, conversation_context=None, max_retries=2):
    cache_usado = False
    
    # Verificar cache primeiro
    cache_key = f"{pergunta[:100]}_{conversation_context is not None}"
    if cache_key in response_cache:
        cached_data, timestamp = response_cache[cache_key]
        if datetime.now() - timestamp < timedelta(seconds=cache_timeout):
            cache_usado = True
            result = cached_data.copy()
            result["cache_usado"] = cache_usado
            return result
    
    # Prompt mais conciso baseado no contexto
    if conversation_context and len(conversation_context) > 0:
        # Manter apenas últimas 2-3 mensagens para contexto
        recent_context = conversation_context[-3:] if len(conversation_context) > 3 else conversation_context
        context_text = " ".join([f"Usuário: {msg.get('user', '')} Bot: {msg.get('bot', '')[:100]}" for msg in recent_context])
        prompt = f"Contexto: {context_text}. Pergunta atual: {pergunta}. Responda de forma breve e direta para pessoa com TEA."
    else:
        prompt = f"Responda de forma breve e clara para pessoa com TEA: {pergunta}"
    
    for attempt in range(max_retries):
        try:
            # Esperar mais tempo entre tentativas para respeitar rate limit
            if attempt > 0:
                wait_time = 30 + (attempt * 30)  # 30s, 60s
                print(f"Aguardando {wait_time}s antes da tentativa {attempt + 1}")
                time.sleep(wait_time)
            
            response = client.chat.completions.create(
                model="meta-llama/Llama-3.3-70B-Instruct-Turbo-Free",
                messages=[{"role": "user", "content": prompt}],
                temperature=0.3,
                max_tokens=400  # Reduzido para respostas mais concisas
            )
            
            bot_response = response.choices[0].message.content.strip()
            
            # Processar resposta para ser mais concisa
            bot_response = processar_resposta_concisa(bot_response)
            
            result = {
                "resposta": bot_response,
                "tipo": determinar_tipo_simples(pergunta),
                "cache_usado": cache_usado
            }
            
            # Cachear resultado
            response_cache[cache_key] = (result, datetime.now())
            
            return result
                
        except Exception as e:
            print(f"Erro na tentativa {attempt + 1}: {str(e)}")
            
            if "429" in str(e):
                if attempt < max_retries - 1:
                    wait_time = 120 + (attempt * 60)  # 2min, 3min
                    print(f"Rate limit atingido. Aguardando {wait_time}s")
                    time.sleep(wait_time)
                    continue
                else:
                    # Usar resposta fallback inteligente
                    fallback_result = gerar_resposta_fallback_inteligente(pergunta, conversation_context)
                    fallback_result["cache_usado"] = False
                    return fallback_result
            
            elif attempt < max_retries - 1:
                time.sleep(10)
                continue
            
            fallback_result = gerar_resposta_fallback_inteligente(pergunta, conversation_context)
            fallback_result["cache_usado"] = False
            return fallback_result

def processar_resposta_concisa(resposta):
    """Torna a resposta mais concisa e amigável para TEA"""
    linhas = resposta.split('\n')
    linhas_filtradas = []
    
    for linha in linhas:
        linha = linha.strip()
        if linha and not linha.startswith('*') and len(linha) > 10:
            # Remover excesso de formatação markdown
            linha = re.sub(r'\*\*(.*?)\*\*', r'\1', linha)  # Remover bold excessivo
            linha = re.sub(r'#{1,6}\s*', '', linha)  # Remover headers markdown
            linhas_filtradas.append(linha)
    
    # Limitar número de linhas
    if len(linhas_filtradas) > 5:
        linhas_filtradas = linhas_filtradas[:4] + ["(Para mais detalhes, me faça perguntas específicas)"]
    
    return '\n'.join(linhas_filtradas)

def gerar_resposta_fallback_inteligente(pergunta, conversation_context=None):
    """Resposta fallback mais inteligente baseada no contexto"""
    pergunta_lower = pergunta.lower()
    
    # Respostas baseadas em padrões comuns
    if any(word in pergunta_lower for word in ['inglês', 'english', 'pronúncia', 'vocabulary']):
        respostas = [
            "Para inglês com TEA:\n\n• Use rotina diária de 15-20 minutos\n• Comece com palavras visuais (imagens + som)\n• Apps: Duolingo, Anki para vocabulário\n• Pratique um som difícil por vez (th, r, vogais)\n\nQue área específica quer focar?",
            "Dicas práticas para inglês:\n\n• Grave sua voz e compare com nativos\n• Use música com letra (comece legendado)\n• Flashcards com imagens\n• Foque em 5-10 palavras novas por semana\n\nSobre o que quer conversar em inglês?",
        ]
        resposta = random.choice(respostas)
        return {"resposta": resposta, "tipo": "english_practice"}
    
    elif any(word in pergunta_lower for word in ['estudar', 'matéria', 'escola', 'prova']):
        respostas = [
            "Para estudos com TEA:\n\n• Ambiente calmo e organizado\n• Pausas de 15min a cada 45min\n• Use timers visuais\n• Material com cores e imagens\n\nQual matéria está estudando?",
            "Estratégia de estudo:\n\n• Divida em pequenas partes\n• Horário fixo todos os dias\n• Recompensas após cada sessão\n• Revise no mesmo horário\n\nEm que posso ajudar especificamente?"
        ]
        resposta = random.choice(respostas)
        return {"resposta": resposta, "tipo": "study_tips"}
    
    elif any(word in pergunta_lower for word in ['tempo', 'organizar', 'rotina']):
        resposta = "Organização do tempo:\n\n• Use agenda visual\n• Blocos de tempo fixos\n• Alarmes para transições\n• Lista de tarefas simples\n\nQue tipo de rotina precisa organizar?"
        return {"resposta": resposta, "tipo": "time_management"}
    
    else:
        # Resposta genérica baseada no contexto
        if conversation_context and len(conversation_context) > 0:
            resposta = f"Entendo sua dúvida. Pode me dar mais detalhes específicos? Isso me ajuda a dar uma resposta mais útil para você."
        else:
            resposta = "Olá! Sou seu assistente para estudos com TEA.\n\nPosso ajudar com:\n• Técnicas de estudo\n• Organização do tempo\n• Inglês e outras matérias\n\nSobre o que gostaria de conversar?"
        
        return {"resposta": resposta, "tipo": "chat"}

def determinar_tipo_simples(pergunta):
    """Determina o tipo baseado em palavras-chave"""
    pergunta_lower = pergunta.lower()
    
    if any(word in pergunta_lower for word in ['plano', 'cronograma', 'estudar', 'matéria']):
        return 'plano_estudos'
    elif any(word in pergunta_lower for word in ['tempo', 'organizar', 'rotina', 'horário']):
        return 'dicas_tempo'
    elif any(word in pergunta_lower for word in ['relatório', 'progresso', 'evolução', 'mês']):
        return 'relatorio_mensal'
    elif any(word in pergunta_lower for word in ['arquivo', 'documento', 'pdf', 'upload']):
        return 'upload'
    else:
        return 'chat'

def gerar_resposta_fallback(pergunta):
    """Gera resposta básica quando a API falha"""
    pergunta_lower = pergunta.lower()
    
    if 'inglês' in pergunta_lower:
        resposta = """Para estudar inglês com TEA, recomendo:

1. **Rotina estruturada**: 20-30 minutos por dia no mesmo horário
2. **Recursos visuais**: Use flashcards, imagens e vídeos legendados
3. **Aplicativos amigáveis**: Duolingo, Anki para vocabulário
4. **Música e filmes**: Com legendas em português primeiro, depois em inglês
5. **Prática gradual**: Comece com palavras básicas, depois frases simples

**Dica especial**: Crie um "diário visual" com palavras novas e suas imagens. Isso ajuda na memorização!

Quer que eu elabore algum destes pontos específicos?"""
        return {"resposta": resposta, "tipo": "plano_estudos"}
    
    elif any(word in pergunta_lower for word in ['estudar', 'matéria', 'escola']):
        resposta = """Posso te ajudar com estratégias de estudo adaptadas para TEA! 

Algumas dicas gerais:
- Ambiente calmo e organizado
- Pausas regulares (técnica Pomodoro adaptada)
- Material visual sempre que possível
- Rotina clara e previsível

Me conte mais especificamente o que você gostaria de estudar para eu dar dicas mais direcionadas."""
        return {"resposta": resposta, "tipo": "chat"}
    
    else:
        resposta = """Olá! Sou seu assistente educacional especializado em apoiar pessoas com TEA. 

Posso te ajudar com:
- Planos de estudo personalizados
- Dicas de organização e tempo
- Estratégias de aprendizagem
- Análise de materiais de estudo

Como posso te ajudar hoje?"""
        return {"resposta": resposta, "tipo": "chat"}

def classificar_simples():
    """Classificação simplificada para reduzir processamento"""
    return {"assunto": "Geral", "subassunto": "Chat", "dificuldade": 3}

def obter_contexto_conversa(conversation_id, user_id, limite=3):
    """Obtém contexto recente da conversa"""
    if not conversation_id:
        return []
    
    try:
        mensagens = Message.query.filter_by(
            conversation_id=conversation_id, 
            user_id=user_id
        ).order_by(Message.timestamp.desc()).limit(limite).all()
        
        contexto = []
        for msg in reversed(mensagens):  # Ordem cronológica
            contexto.append({
                'user': msg.user_message[:150],  # Limitar tamanho
                'bot': msg.bot_response[:150]
            })
        
        return contexto
    except Exception as e:
        print(f"Erro ao obter contexto: {e}")
        return []

# Rotas
@app.route("/")
@login_required
def home():
    return render_template("index.html")

@app.route("/chat", methods=["POST"])
@login_required
def chat():
    try:
        data = request.get_json()
        user_message = data.get("message", "").strip()
        conversation_id = data.get("conversation_id")

        if not user_message:
            return jsonify({"error": "Mensagem vazia"}), 400

        # Gerenciar conversa
        if conversation_id:
            conversation = db.session.get(Conversation, conversation_id)
            if not conversation or conversation.user_id != current_user.id:
                return jsonify({"error": "Conversa inválida"}), 403
        else:
            conversation = Conversation(
                user_id=current_user.id, 
                title=user_message[:50] + "..." if len(user_message) > 50 else user_message
            )
            db.session.add(conversation)
            db.session.commit()

        # Obter contexto da conversa
        contexto = obter_contexto_conversa(conversation.id, current_user.id)
        
        # Chamar LLM com contexto
        llm_response = call_llm_one_shot(user_message, contexto)
        bot_message = llm_response["resposta"]
        tipo = llm_response.get("tipo", "chat")
        cache_usado = llm_response.get("cache_usado", False)
        
        # Converter markdown para HTML (mais restritivo)
        bot_message_html = md_to_html(bot_message, extensions=["fenced_code"])
        # Limitar tags HTML permitidas
        bot_message_html = re.sub(r'<h[1-6].*?>', '', bot_message_html)  # Remover headers
        bot_message_html = re.sub(r'</h[1-6]>', '', bot_message_html)

        # Salvar no banco
        classificacao = classificar_simples()
        mensagem = Message(
            user_id=current_user.id,
            conversation_id=conversation.id,
            user_message=user_message,
            bot_response=bot_message,
            assunto=classificacao["assunto"],
            subassunto=classificacao["subassunto"],
            dificuldade=classificacao["dificuldade"]
        )

        db.session.add(mensagem)
        db.session.commit()

        return jsonify({
            "response": bot_message_html, 
            "conversation_id": conversation.id,
            "classificacao": tipo,
            "cache_usado": cache_usado
        })

    except Exception as e:
        print("Erro no /chat:", str(e))
        return jsonify({
            "error": "Temporariamente indisponível. Tente novamente em alguns minutos.",
            "tipo_erro": "rate_limit" if "429" in str(e) else "general"
        }), 500

@app.route("/upload", methods=["POST"])
@login_required
def upload():
    file = request.files.get("file")
    if not file:
        return jsonify({"error": "Arquivo não enviado"}), 400

    filename = secure_filename(file.filename)
    ext = filename.rsplit('.', 1)[-1].lower()

    # Validação de tamanho de arquivo (máximo 10MB)
    MAX_FILE_SIZE = 10 * 1024 * 1024  # 10MB
    file.seek(0, 2)  # Ir para o final do arquivo
    file_size = file.tell()  # Obter o tamanho
    file.seek(0)  # Voltar para o início
    
    if file_size > MAX_FILE_SIZE:
        return jsonify({"error": "Arquivo muito grande (máximo 10MB)"}), 400

    try:
        # Processar arquivo
        content = ""
        if ext == "txt":
            content = file.read().decode("utf-8")[:2000]  # Limitar conteúdo
        elif ext == "pdf":
            reader = PyPDF2.PdfReader(file)
            content = "\n".join(page.extract_text() or "" for page in reader.pages[:3])[:2000]  # Max 3 páginas
        elif ext == "docx":
            doc = docx.Document(file)
            content = "\n".join(p.text for p in doc.paragraphs[:20])[:2000]  # Max 20 parágrafos
        elif ext in ["xls", "xlsx"]:
            df = pd.read_excel(file, nrows=50)  # Max 50 linhas
            content = df.head(10).to_string(index=False)[:2000]
        elif ext == "pptx":
            prs = Presentation(file)
            slides_text = []
            for i, slide in enumerate(prs.slides[:5]):  # Max 5 slides
                for shape in slide.shapes:
                    if hasattr(shape, "text"):
                        slides_text.append(shape.text)
            content = "\n".join(slides_text)[:2000]
        elif ext in ["jpg", "jpeg", "png"]:
            image = Image.open(file.stream)
            content = pytesseract.image_to_string(image)[:1000]  # Limitar OCR
        else:
            return jsonify({"error": "Tipo não suportado"}), 400

        # Análise otimizada
        pergunta = f"Analise: {content[:800]}"  # Limitar ainda mais
        llm_response = call_llm_one_shot(pergunta)
        bot_message = llm_response["resposta"]
        bot_message_html = md_to_html(bot_message, extensions=["fenced_code"])

        # Salvar no banco
        mensagem = Message(
            user_id=current_user.id, 
            user_message=f"[Arquivo: {filename}]", 
            bot_response=bot_message,
            assunto="Upload",
            subassunto="Análise",
            dificuldade=3
        )
        db.session.add(mensagem)
        db.session.commit()

        return jsonify({"response": bot_message_html})

    except Exception as e:
        print(f"Erro no upload: {str(e)}")
        return jsonify({"error": str(e)}), 500

@app.route("/plano-estudos", methods=["GET"])
@login_required
def plano_estudos():
    try:
        # Buscar dados limitados
        historico = Message.query.filter_by(user_id=current_user.id)\
            .order_by(Message.timestamp.desc()).limit(10).all()
        
        if not historico:
            return jsonify({
                "plano": "Continue usando o chat para gerar seu plano personalizado!",
                "metadata": {"total_interacoes": 0, "ultima_atualizacao": "N/A"}
            })
        
        # Resumo dos dados
        assuntos = {}
        for h in historico:
            if h.assunto:
                assuntos[h.assunto] = assuntos.get(h.assunto, 0) + 1
        
        top_assuntos = list(assuntos.keys())[:3]
        
        # Prompt otimizado
        pergunta = f"Plano de estudos TEA baseado em {len(historico)} interações. Assuntos: {', '.join(top_assuntos)}. Seja conciso."
        
        llm_response = call_llm_one_shot(pergunta)
        plano_texto = llm_response["resposta"]
        
        return jsonify({
            "plano": plano_texto,
            "metadata": {
                "total_interacoes": len(historico),
                "ultima_atualizacao": datetime.utcnow().strftime("%d/%m/%Y %H:%M")
            }
        })
        
    except Exception as e:
        print(f"Erro no plano de estudos: {str(e)}")
        return jsonify({
            "plano": "Erro ao gerar plano. Tente novamente.",
            "metadata": {"total_interacoes": 0, "ultima_atualizacao": "Erro"}
        })

@app.route("/relatorio-mensal", methods=["GET"])
@login_required
def relatorio_mensal():
    try:
        data_limite = datetime.utcnow() - timedelta(days=30)
        historico = Message.query.filter_by(user_id=current_user.id)\
            .filter(Message.timestamp >= data_limite)\
            .order_by(Message.timestamp.desc()).limit(15).all()
        
        if not historico:
            return jsonify({
                "relatorio": "Não há dados dos últimos 30 dias.",
                "periodo": "Últimos 30 dias",
                "total_interacoes": 0
            })
        
        # Prompt otimizado
        pergunta = f"Relatório mensal TEA: {len(historico)} interações em 30 dias. Seja conciso com evolução e próximos passos."
        
        llm_response = call_llm_one_shot(pergunta)
        relatorio_texto = llm_response["resposta"]
        
        return jsonify({
            "relatorio": relatorio_texto,
            "periodo": f"Últimos 30 dias",
            "total_interacoes": len(historico)
        })
        
    except Exception as e:
        print(f"Erro no relatório mensal: {str(e)}")
        return jsonify({
            "relatorio": "Erro ao gerar relatório.",
            "periodo": "Últimos 30 dias",
            "total_interacoes": 0
        })

@app.route("/dicas-tempo", methods=["GET"])
@login_required
def dicas_tempo():
    try:
        historico = Message.query.filter_by(user_id=current_user.id)\
            .order_by(Message.timestamp.desc()).limit(10).all()
        
        if not historico:
            return jsonify({
                "dicas": "Continue usando o chat para dicas personalizadas!"
            })
        
        # Prompt otimizado
        pergunta = f"Dicas tempo TEA baseado em {len(historico)} interações. Seja prático e conciso."
        
        llm_response = call_llm_one_shot(pergunta)
        dicas_texto = llm_response["resposta"]
        
        return jsonify({"dicas": dicas_texto})
        
    except Exception as e:
        print(f"Erro nas dicas de tempo: {str(e)}")
        return jsonify({"dicas": "Erro ao gerar dicas."})

@app.route("/exportar-pdf", methods=["POST"])
@login_required
def exportar_pdf():
    data = request.get_json()
    tipo = data.get("tipo", "plano")
    conteudo = data.get("conteudo", "")
    titulo = data.get("titulo", "Documento")
    
    if not conteudo:
        return jsonify({"error": "Conteúdo não fornecido"}), 400
    
    try:
        buffer = BytesIO()
        doc = SimpleDocTemplate(buffer, pagesize=A4, rightMargin=72, leftMargin=72, topMargin=72, bottomMargin=18)
        
        styles = getSampleStyleSheet()
        title_style = ParagraphStyle(
            'CustomTitle',
            parent=styles['Heading1'],
            fontSize=18,
            spaceAfter=30,
            alignment=TA_CENTER,
            textColor='#2c3e50'
        )
        
        normal_style = ParagraphStyle(
            'CustomNormal',
            parent=styles['Normal'],
            fontSize=12,
            spaceAfter=12,
            alignment=TA_JUSTIFY,
            leading=16
        )
        
        story = []
        story.append(Paragraph(titulo, title_style))
        story.append(Spacer(1, 20))
        
        info = f"<b>Usuário:</b> {current_user.username}<br/>"
        info += f"<b>Data:</b> {datetime.utcnow().strftime('%d/%m/%Y às %H:%M')}<br/>"
        info += f"<b>Tipo:</b> {'Plano de Estudos' if tipo == 'plano' else 'Relatório Mensal'}"
        
        story.append(Paragraph(info, normal_style))
        story.append(Spacer(1, 20))
        
        paragrafos = conteudo.split('\n\n')
        for paragrafo in paragrafos:
            if paragrafo.strip():
                paragrafo = paragrafo.replace('**', '<b>').replace('**', '</b>')
                story.append(Paragraph(paragrafo, normal_style))
                story.append(Spacer(1, 10))
        
        doc.build(story)
        
        pdf_data = buffer.getvalue()
        buffer.close()
        pdf_base64 = base64.b64encode(pdf_data).decode()
        
        timestamp = datetime.utcnow().strftime("%Y%m%d_%H%M%S")
        filename = f"{'plano' if tipo == 'plano' else 'relatorio'}_{current_user.username}_{timestamp}.pdf"
        
        return jsonify({
            "success": True,
            "pdf": pdf_base64,
            "filename": filename,
            "message": "PDF gerado com sucesso!"
        })
        
    except Exception as e:
        print(f"Erro PDF: {e}")
        return jsonify({"error": "Erro ao gerar PDF"}), 500

# Rotas de autenticação
@app.route("/login", methods=["GET"])
def login_page():
    return render_template("login.html")

@app.route("/login", methods=["POST"])
def login():
    data = request.form if request.form else request.get_json()
    username = data.get("username")
    password = data.get("password")

    user = User.query.filter_by(username=username).first()

    if user and check_password_hash(user.password, password):
        login_user(user)
        return redirect("/") if request.form else jsonify({"message": "Login realizado com sucesso"})

    if request.form:
        return render_template("login.html", error="Credenciais inválidas")
    return jsonify({"error": "Credenciais inválidas"}), 401

@app.route("/register", methods=["GET"])
def register_page():
    return render_template("register.html")

@app.route("/register", methods=["POST"])
def register():
    data = request.form if request.form else request.get_json()
    username = data.get("username")
    password = data.get("password")

    if len(password) < 5 or len(password) > 15:
        return render_template("register.html", error="A senha deve ter entre 5 e 15 caracteres.")

    if User.query.filter_by(username=username).first():
        return render_template("register.html", error="Usuário já existe")

    hashed_password = generate_password_hash(password)
    user = User(username=username, password=hashed_password)
    db.session.add(user)
    db.session.commit()

    return redirect("/login")

@app.route("/logout", methods=["POST", "GET"])
@login_required
def logout():
    logout_user()
    return redirect("/login")

@app.route("/nova-conversa", methods=["POST"])
@login_required
def nova_conversa():
    conversa = Conversation(user_id=current_user.id, title="Nova conversa")
    db.session.add(conversa)
    db.session.commit()
    return jsonify({"message": "Conversa criada", "conversa_id": conversa.id})

@app.route("/historico", methods=["GET"])
@login_required
def historico():
    conversas = Conversation.query.filter_by(user_id=current_user.id)\
        .order_by(Conversation.created_at.desc()).limit(20).all()
    data = []
    for c in conversas:
        data.append({
            "id": c.id,
            "title": c.title,
            "created_at": c.created_at.strftime("%d/%m/%Y %H:%M")
        })
    return jsonify(data)

@app.route("/mensagens/<int:conversa_id>")
@login_required
def mensagens(conversa_id):
    conversa = Conversation.query.get_or_404(conversa_id)
    if conversa.user_id != current_user.id:
        return jsonify({"error": "Acesso negado"}), 403

    mensagens = Message.query.filter_by(conversation_id=conversa_id)\
        .order_by(Message.timestamp.asc()).limit(50).all()  # Limitar mensagens
    
    return jsonify([
        {
            "usuario": msg.user_message,
            "assistente": md_to_html(msg.bot_response, extensions=["fenced_code"]),
            "timestamp": msg.timestamp.strftime("%H:%M")
        } for msg in mensagens
    ])

# Criar o banco de dados se necessário
if __name__ == "__main__":
    with app.app_context():
        db.create_all()
    app.run(debug=True)