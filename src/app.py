
import os
import sqlite3
import time
import secrets
import smtplib

from email.message import EmailMessage

from datetime import datetime, timedelta
from functools import wraps
from threading import Lock

import cv2
import numpy as np

from flask import (
    Flask,
    jsonify,
    request,
    render_template,
    session,
    redirect,
    url_for,
    flash,
    send_from_directory
)

from flask_cors import CORS
from flask_bcrypt import Bcrypt

from flask_limiter import Limiter
from flask_limiter.util import get_remote_address
from itsdangerous import URLSafeTimedSerializer, BadSignature, SignatureExpired

from ultralytics import YOLO


# ==========================================
# CAMINHOS DO PROJETO
# ==========================================

# Descobre a localização das pastas.
PASTA_SRC = os.path.dirname(os.path.abspath(__file__))
PASTA_PROJETO = os.path.dirname(PASTA_SRC)
PASTA_DADOS = os.path.abspath(
    os.environ.get("WORKGUARD_DATA_DIR") or PASTA_PROJETO
)

PASTA_TEMPLATES = os.path.join(PASTA_SRC, "templates")
PASTA_STATIC = os.path.join(PASTA_SRC, "static")

# Caminho do modelo de inteligência artificial.
CAMINHO_MODELO = os.path.join(
    PASTA_PROJETO,
    "yolo11n.pt"
)

# Caminho persistente do banco de dados.
CAMINHO_BANCO = os.path.join(PASTA_DADOS, "workguard.db")

# Pasta persistente onde as fotografias serão armazenadas.
PASTA_SALVOS = os.path.join(PASTA_DADOS, "salvos")

# Cria as pastas de dados caso ainda não existam.
os.makedirs(PASTA_DADOS, exist_ok=True)
os.makedirs(PASTA_SALVOS, exist_ok=True)


# ==========================================
# CONFIGURAÇÃO DO FLASK
# ==========================================

app = Flask(
    __name__,
    template_folder=PASTA_TEMPLATES,
    static_folder=PASTA_STATIC,
    static_url_path="/static"
)

# Permite a comunicação entre a interface e a API.
CORS(app)


# ==========================================
# SEGURANÇA E AUTENTICAÇÃO
# ==========================================

# Recupera a chave secreta das variáveis de ambiente.
CHAVE_SECRETA = os.environ.get("SECRET_KEY")

ARQUIVO_CHAVE_SECRETA = os.path.join(
    PASTA_DADOS,
    ".secret_key"
)

# Cria uma chave persistente caso não exista.
if not CHAVE_SECRETA:

    if os.path.exists(ARQUIVO_CHAVE_SECRETA):

        with open(
            ARQUIVO_CHAVE_SECRETA,
            "r",
            encoding="utf-8"
        ) as arquivo:

            CHAVE_SECRETA = arquivo.read().strip()

    else:

        CHAVE_SECRETA = secrets.token_hex(32)

        with open(
            ARQUIVO_CHAVE_SECRETA,
            "w",
            encoding="utf-8"
        ) as arquivo:

            arquivo.write(CHAVE_SECRETA)


app.config["SECRET_KEY"] = CHAVE_SECRETA

# Protege os cookies da sessão.
app.config["SESSION_COOKIE_HTTPONLY"] = True
app.config["SESSION_COOKIE_SAMESITE"] = "Lax"

# Ative somente quando estiver utilizando HTTPS.
app.config["SESSION_COOKIE_SECURE"] = (
    os.environ.get("COOKIE_SECURE", "false").lower() == "true"
)

# Define a duração máxima da sessão.
app.config["PERMANENT_SESSION_LIFETIME"] = timedelta(hours=8)

# Limita o tamanho dos arquivos recebidos.
app.config["MAX_CONTENT_LENGTH"] = 10 * 1024 * 1024

# Inicializa a criptografia das senhas.
bcrypt = Bcrypt(app)

# Limita tentativas de acesso.
limiter = Limiter(
    get_remote_address,
    app=app,
    default_limits=[]
)


# ==========================================
# CONFIGURAÇÕES DE DESEMPENHO
# ==========================================

TAMANHO_IMAGEM_YOLO = 320

CONFIANCA_MINIMA = 0.35


# ==========================================
# ESTADO DA CAPTURA
# ==========================================

# Tempo que a pessoa precisa permanecer na área antes da primeira foto.
TEMPO_CONFIRMACAO_CAPTURA = 2

# Intervalo entre fotos enquanto a pessoa permanecer na área.
TEMPO_ESPERA_CAPTURA = 8

estados_captura = {}
lock_estados_captura = Lock()
lock_modelo = Lock()


# ==========================================
# BANCO DE DADOS
# ==========================================

def criar_tabela():

    # Abre conexão com o banco de dados.
    conexao = sqlite3.connect(CAMINHO_BANCO)

    cursor = conexao.cursor()

    # Cria a tabela de ocorrências.
    cursor.execute("""
        CREATE TABLE IF NOT EXISTS ocorrencias (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            data_hora TEXT NOT NULL,
            tipo TEXT NOT NULL,
            foto TEXT NOT NULL
        )
    """)

    # Cria a tabela de usuários.
    cursor.execute("""
        CREATE TABLE IF NOT EXISTS usuarios (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            nome TEXT NOT NULL,
            email TEXT NOT NULL UNIQUE,
            senha TEXT NOT NULL,
            email_verificado INTEGER DEFAULT 0,
            criado_em TEXT NOT NULL
        )
    """)

    cursor.execute("PRAGMA table_info(ocorrencias)")
    colunas_ocorrencias = {
        coluna[1]
        for coluna in cursor.fetchall()
    }

    if "usuario_id" not in colunas_ocorrencias:
        cursor.execute(
            "ALTER TABLE ocorrencias ADD COLUMN usuario_id INTEGER"
        )

    cursor.execute("""
        CREATE INDEX IF NOT EXISTS idx_ocorrencias_usuario_id_id
        ON ocorrencias (usuario_id, id)
    """)

    conexao.commit()
    conexao.close()

    print("Banco de dados preparado!")


# Prepara as tabelas na inicialização.
criar_tabela()


# ==========================================
# FUNÇÕES DE AUTENTICAÇÃO
# ==========================================

def login_obrigatorio(funcao):

    # Impede o acesso às páginas sem autenticação.
    @wraps(funcao)
    def verificar_login(*args, **kwargs):

        if "usuario_id" not in session:

            # APIs precisam responder com JSON,
            # em vez de devolver uma página HTML de login.
            if (
                request.path == "/detectar"
                or request.path == "/api/ocorrencias"
                or request.path.startswith("/fotos/")
            ):

                return jsonify({
                    "erro": "Você precisa fazer login."
                }), 401

            # Redireciona para a página de login.
            return redirect(url_for("login"))

        return funcao(*args, **kwargs)

    return verificar_login


def buscar_usuario_por_email(email):

    # Abre o banco de dados.
    conexao = sqlite3.connect(CAMINHO_BANCO)

    # Permite acessar os resultados pelo nome das colunas.
    conexao.row_factory = sqlite3.Row

    cursor = conexao.cursor()

    # Procura um usuário pelo e-mail.
    cursor.execute(
        "SELECT * FROM usuarios WHERE email = ?",
        (email,)
    )

    usuario = cursor.fetchone()

    conexao.close()

    return usuario


def criar_serializador_recuperacao():
    return URLSafeTimedSerializer(
        CHAVE_SECRETA,
        salt="workguard-recuperacao-senha"
    )


def enviar_email_recuperacao(email, nome, link):
    remetente = os.environ.get("GMAIL_USER", "").strip()
    senha_aplicativo = os.environ.get("GMAIL_APP_PASSWORD", "").strip()

    if not remetente or not senha_aplicativo:
        raise RuntimeError(
            "Configure GMAIL_USER e GMAIL_APP_PASSWORD no servidor."
        )

    mensagem = EmailMessage()
    mensagem["Subject"] = "Recuperacao da senha - WorkGuard AI"
    mensagem["From"] = remetente
    mensagem["To"] = email
    mensagem.set_content(
        f"""Olá, {nome}.

Recebemos uma solicitação para redefinir a sua senha no WorkGuard AI.

Acesse o link abaixo dentro de 30 minutos:
{link}

Se você não solicitou esta alteração, ignore este e-mail.

WorkGuard AI
"""
    )

    with smtplib.SMTP_SSL("smtp.gmail.com", 465, timeout=15) as servidor:
        servidor.login(remetente, senha_aplicativo)
        servidor.send_message(mensagem)


# ==========================================
# ROTA DE LOGIN
# ==========================================

@app.route("/login", methods=["GET", "POST"])
@limiter.limit("5 per minute", methods=["POST"])
def login():

    # Se já estiver conectado, abre o painel.
    if "usuario_id" in session:
        return redirect(url_for("inicio"))

    if request.method == "POST":

        # Recebe os dados enviados pelo formulário.
        email = request.form.get(
            "email",
            ""
        ).strip().lower()

        senha = request.form.get(
            "senha",
            ""
        )

        # Verifica se os campos foram preenchidos.
        if not email or not senha:
            flash("Preencha todos os campos.")
            return render_template("login.html")

        # Procura o usuário no banco de dados.
        usuario = buscar_usuario_por_email(email)

        # Confere se o usuário existe e se a senha está correta.
        if usuario and bcrypt.check_password_hash(
            usuario["senha"],
            senha
        ):

            # Limpa qualquer sessão anterior.
            session.clear()

            # Armazena os dados do usuário conectado.
            session["usuario_id"] = usuario["id"]
            session["usuario_nome"] = usuario["nome"]

            # Define a sessão como permanente.
            session.permanent = True

            flash("Login realizado com sucesso!")

            return redirect(url_for("inicio"))

        flash("E-mail ou senha incorretos.")

    return render_template("login.html")


# ==========================================
# RECUPERAÇÃO DE SENHA
# ==========================================

@app.route("/esqueci-senha", methods=["GET", "POST"])
@limiter.limit("5 per minute", methods=["POST"])
def esqueci_senha():

    if "usuario_id" in session:
        return redirect(url_for("inicio"))

    if request.method == "POST":
        email = request.form.get("email", "").strip().lower()

        if not email:
            flash("Digite o seu e-mail.")
            return render_template("esqueci_senha.html")

        usuario = buscar_usuario_por_email(email)

        if usuario:
            serializador = criar_serializador_recuperacao()
            token = serializador.dumps({
                "email": email,
                "purpose": "password_reset"
            })

            rota_reset = url_for(
                "redefinir_senha",
                token=token,
                _external=True
            )
            base_publica = os.environ.get("APP_PUBLIC_URL", "").strip().rstrip("/")

            if base_publica:
                rota_reset = f"{base_publica}/redefinir-senha/{token}"

            try:
                enviar_email_recuperacao(
                    email,
                    usuario["nome"],
                    rota_reset
                )
            except (smtplib.SMTPException, OSError, RuntimeError):
                flash("Não foi possível enviar o e-mail agora. Tente novamente.")
                return render_template("esqueci_senha.html")

        flash(
            "Se existir uma conta com este e-mail, "
            "você receberá o link de recuperação."
        )
        return redirect(url_for("login"))

    return render_template("esqueci_senha.html")


@app.route("/redefinir-senha/<token>", methods=["GET", "POST"])
@limiter.limit("10 per minute")
def redefinir_senha(token):

    if "usuario_id" in session:
        return redirect(url_for("inicio"))

    serializador = criar_serializador_recuperacao()

    try:
        dados = serializador.loads(token, max_age=30 * 60)
    except SignatureExpired:
        flash("Este link expirou. Solicite uma nova recuperação.")
        return redirect(url_for("esqueci_senha"))
    except BadSignature:
        flash("Este link de recuperação é inválido.")
        return redirect(url_for("esqueci_senha"))

    if dados.get("purpose") != "password_reset":
        flash("Este link de recuperação é inválido.")
        return redirect(url_for("esqueci_senha"))

    email = dados.get("email", "")
    usuario = buscar_usuario_por_email(email)

    if not usuario:
        flash("Não foi possível localizar esta conta.")
        return redirect(url_for("esqueci_senha"))

    if request.method == "POST":
        senha = request.form.get("senha", "")
        confirmar_senha = request.form.get("confirmar_senha", "")

        if len(senha) < 8:
            flash("A senha precisa ter pelo menos 8 caracteres.")
            return render_template("redefinir_senha.html", token=token)

        if len(senha.encode("utf-8")) > 72:
            flash("A senha ultrapassa o limite permitido.")
            return render_template("redefinir_senha.html", token=token)

        if senha != confirmar_senha:
            flash("As senhas não coincidem.")
            return render_template("redefinir_senha.html", token=token)

        senha_hash = bcrypt.generate_password_hash(
            senha
        ).decode("utf-8")

        conexao = sqlite3.connect(CAMINHO_BANCO)
        cursor = conexao.cursor()
        cursor.execute(
            "UPDATE usuarios SET senha = ? WHERE id = ?",
            (senha_hash, usuario["id"])
        )
        conexao.commit()
        conexao.close()

        flash("Senha redefinida com sucesso! Faça seu login.")
        return redirect(url_for("login"))

    return render_template("redefinir_senha.html", token=token)


# ==========================================
# ROTA DE CADASTRO
# ==========================================

@app.route("/cadastro", methods=["GET", "POST"])
@limiter.limit("5 per minute", methods=["POST"])
def cadastro():

    # Usuário conectado não precisa criar outra conta.
    if "usuario_id" in session:
        return redirect(url_for("inicio"))

    if request.method == "POST":

        # Recebe os dados do formulário.
        nome = request.form.get("nome", "").strip()
        email = request.form.get("email", "").strip().lower()
        senha = request.form.get("senha", "")
        confirmar_senha = request.form.get("confirmar_senha", "")

        # Verifica os campos obrigatórios.
        if not nome or not email or not senha or not confirmar_senha:
            flash("Preencha todos os campos.")
            return render_template("cadastro.html")

        # Limita o tamanho do nome.
        if len(nome) > 100:
            flash("O nome deve ter no máximo 100 caracteres.")
            return render_template("cadastro.html")

        # Faz uma validação básica do e-mail.
        if "@" not in email or "." not in email.split("@")[-1]:
            flash("Digite um e-mail válido.")
            return render_template("cadastro.html")

        # Verifica o tamanho mínimo da senha.
        if len(senha) < 8:
            flash("A senha precisa ter pelo menos 8 caracteres.")
            return render_template("cadastro.html")

        # Verifica o limite de bytes do bcrypt.
        if len(senha.encode("utf-8")) > 72:
            flash("A senha ultrapassa o limite permitido.")
            return render_template("cadastro.html")

        # Confere se as senhas são iguais.
        if senha != confirmar_senha:
            flash("As senhas não coincidem.")
            return render_template("cadastro.html")

        # Verifica se o e-mail já está cadastrado.
        if buscar_usuario_por_email(email):
            flash("Não foi possível criar a conta com esses dados.")
            return render_template("cadastro.html")

        # Criptografa a senha antes de armazená-la.
        senha_hash = bcrypt.generate_password_hash(
            senha
        ).decode("utf-8")

        conexao = sqlite3.connect(CAMINHO_BANCO)
        cursor = conexao.cursor()

        try:

            # Insere o novo usuário no banco de dados.
            cursor.execute("""
                INSERT INTO usuarios (
                    nome,
                    email,
                    senha,
                    email_verificado,
                    criado_em
                )
                VALUES (?, ?, ?, ?, ?)
            """, (
                nome,
                email,
                senha_hash,
                0,
                datetime.now().strftime("%Y-%m-%d %H:%M:%S")
            ))

            conexao.commit()

        except sqlite3.IntegrityError:

            flash("Não foi possível criar a conta com esses dados.")
            return render_template("cadastro.html")

        finally:
            conexao.close()

        flash("Conta criada com sucesso! Faça seu login.")

        return redirect(url_for("login"))

    return render_template("cadastro.html")


# ==========================================
# ROTA DE LOGOUT
# ==========================================

@app.route("/logout", methods=["POST"])
@login_obrigatorio
def logout():

    # Encerra a sessão atual.
    session.clear()

    flash("Você saiu da sua conta.")

    return redirect(url_for("login"))


# ==========================================
# CARREGA O MODELO YOLO
# ==========================================

print("Iniciando WorkGuard AI...")

# Verifica se o arquivo do modelo existe.
if not os.path.isfile(CAMINHO_MODELO):
    raise FileNotFoundError(
        f"Modelo YOLO não encontrado: {CAMINHO_MODELO}"
    )

# Carrega o modelo de inteligência artificial.
model = YOLO(CAMINHO_MODELO)

print("Modelo YOLO carregado com sucesso!")


# ==========================================
# ROTA PRINCIPAL
# ==========================================

@app.route("/")
@login_obrigatorio
def inicio():

    # Exibe o painel para o usuário autenticado.
    return render_template("index.html")


# ==========================================
# GALERIA DE OCORRÊNCIAS
# ==========================================

@app.route("/api/ocorrencias")
@login_obrigatorio
def listar_ocorrencias():

    # Consulta as 30 ocorrências mais recentes.
    conexao = sqlite3.connect(CAMINHO_BANCO)
    conexao.row_factory = sqlite3.Row

    cursor = conexao.cursor()

    try:

        cursor.execute("""
            SELECT id, data_hora, tipo, foto
            FROM ocorrencias
            WHERE usuario_id = ?
            ORDER BY id DESC
            LIMIT 30
        """, (session["usuario_id"],))

        ocorrencias = cursor.fetchall()

    finally:
        conexao.close()

    resultado = []

    for ocorrencia in ocorrencias:

        # Recupera apenas o nome do arquivo.
        nome_foto = os.path.basename(ocorrencia["foto"])

        caminho_foto = os.path.join(
            PASTA_SALVOS,
            nome_foto
        )

        # Só apresenta registros cuja fotografia existe.
        if not os.path.isfile(caminho_foto):
            continue

        resultado.append({
            "id": ocorrencia["id"],
            "data_hora": ocorrencia["data_hora"],
            "tipo": ocorrencia["tipo"],
            "imagem_url": url_for(
                "servir_foto",
                nome_foto=nome_foto
            )
        })

    return jsonify({
        "ocorrencias": resultado
    })


# ==========================================
# EXIBIR FOTOGRAFIAS COM SEGURANÇA
# ==========================================

@app.route("/fotos/<nome_foto>")
@login_obrigatorio
def servir_foto(nome_foto):

    # Impede tentativas de acessar arquivos fora da pasta salvos.
    nome_seguro = os.path.basename(nome_foto)

    if nome_seguro != nome_foto:
        return jsonify({
            "erro": "Arquivo inválido."
        }), 400

    caminho_foto = os.path.join(
        PASTA_SALVOS,
        nome_seguro
    )

    conexao = sqlite3.connect(CAMINHO_BANCO)

    try:
        cursor = conexao.cursor()
        cursor.execute("""
            SELECT 1
            FROM ocorrencias
            WHERE usuario_id = ? AND foto = ?
            LIMIT 1
        """, (
            session["usuario_id"],
            caminho_foto
        ))
        pertence_usuario = cursor.fetchone() is not None
    finally:
        conexao.close()

    if not pertence_usuario:
        return jsonify({
            "erro": "Fotografia não encontrada."
        }), 404

    if not os.path.isfile(caminho_foto):
        return jsonify({
            "erro": "Fotografia não encontrada."
        }), 404

    # Entrega a fotografia ao navegador.
    return send_from_directory(
        PASTA_SALVOS,
        nome_seguro
    )


# ==========================================
# SOM DO ALARME
# ==========================================

@app.route("/alarme.wav") #@app.route, informa ao flask que a aquele endereço sera acessivel, o alarme.wav é o endereço que eu acesso para buscar o audio
@login_obrigatorio # esse é o decorador, ele exige que usuario esteja logado para acessar a rota
def servir_alarme(): # def  servir_alarme, é o nome que eu escolhi para elarme.  () indica que ela nao recebe parametros, e o : indica que o bloco de codigo vai comecar
    return send_from_directory( # o return devolve o resultado para quem chamou a função, o send_from_directory é uma função do flask que envia um arquivo de um diretório especifico para o navegador, nesse caso ele vai enviar o arquivo alarme.wav que esta na pasta PASTA_SRC
        PASTA_SRC, #variável que informa em qual pasta está o arquivo.
        "alarme.wav", #nome do arquivo de áudio.
        mimetype="audio/wav" #: informa que o arquivo é um áudio no formato WAV
    )


# ==========================================
# ROTA DE DETECÇÃO
# ==========================================

@app.route("/detectar", methods=["POST"])
@login_obrigatorio
def detectar():

    usuario_id = session["usuario_id"]
    pessoa_capturada = False

    # Indica se uma ocorrência foi registrada nesta requisição.
    nova_ocorrencia = False

    try:

        # ======================================
        # VERIFICA SE RECEBEU UMA IMAGEM
        # ======================================

        if "imagem" not in request.files:
            return jsonify({
                "erro": "Nenhuma imagem foi enviada."
            }), 400

        arquivo = request.files["imagem"]

        # ======================================
        # LÊ A IMAGEM RECEBIDA
        # ======================================

        dados = arquivo.read()

        # Converte os bytes em um array NumPy.
        array = np.frombuffer(
            dados,
            np.uint8
        )

        # Decodifica a imagem para o formato OpenCV.
        frame = cv2.imdecode(
            array,
            cv2.IMREAD_COLOR
        )

        if frame is None:
            return jsonify({
                "erro": "Não foi possível ler a imagem."
            }), 400

        # ======================================
        # DIMENSÕES DA IMAGEM
        # ======================================

        altura, largura = frame.shape[:2]

        # ======================================
        # DEFINE A ÁREA RESTRITA
        # ======================================

        # A área começa em 60% da largura.
        area_inicio_x = int(largura * 0.60)

        # Define o início vertical da área.
        area_inicio_y = int(altura * 0.20)

        # Define o final vertical da área.
        area_fim_y = int(altura * 0.80)

        # ======================================
        # EXECUTA A INTELIGÊNCIA ARTIFICIAL
        # ======================================

        with lock_modelo:
            results = model(
                frame,
                imgsz=TAMANHO_IMAGEM_YOLO,
                conf=CONFIANCA_MINIMA,
                classes=[0],
                verbose=False
            )

        pessoas = 0
        riscos = 0
        deteccoes = []

        # Indica se existe alguém na área restrita.
        pessoa_na_area = False

        # ======================================
        # ANALISA AS DETECÇÕES
        # ======================================

        for box in results[0].boxes:

            # Recupera a classe identificada pelo YOLO.
            classe = int(box.cls[0])

            # Classe 0 representa uma pessoa.
            if classe != 0:
                continue

            pessoas += 1

            # Recupera as coordenadas da pessoa.
            x1, y1, x2, y2 = map(
                int,
                box.xyxy[0]
            )

            # Calcula o centro da pessoa.
            centro_x = (x1 + x2) // 2
            centro_y = (y1 + y2) // 2

            # Verifica se o centro está dentro da área restrita.
            em_risco = (
                centro_x >= area_inicio_x
                and area_inicio_y <= centro_y <= area_fim_y
            )

            deteccoes.append({
                "x1": x1,
                "y1": y1,
                "x2": x2,
                "y2": y2,
                "risco": em_risco
            })

            if em_risco:

                riscos += 1
                pessoa_na_area = True

                # Desenha uma caixa vermelha na pessoa.
                cv2.rectangle(
                    frame,
                    (x1, y1),
                    (x2, y2),
                    (0, 0, 255),
                    3
                )

                # Identifica visualmente a situação de risco.
                cv2.putText(
                    frame,
                    "RISCO!",
                    (x1, max(y1 - 10, 20)),
                    cv2.FONT_HERSHEY_SIMPLEX,
                    0.8,
                    (0, 0, 255),
                    2
                )

        # ======================================
        # CAPTURA DA OCORRÊNCIA
        # ======================================

        with lock_estados_captura:

            estado = estados_captura.get(usuario_id)

            if estado is None:
                estado = {
                    "inicio_presenca_risco": None,
                    "pessoa_capturada": False,
                    "ultima_captura": 0.0
                }
                estados_captura[usuario_id] = estado

            agora = time.monotonic()

            if pessoa_na_area:

                if estado["inicio_presenca_risco"] is None:
                    estado["inicio_presenca_risco"] = agora

                tempo_confirmado = (
                    agora - estado["inicio_presenca_risco"]
                )
                tempo_desde_ultima_foto = (
                    agora - estado["ultima_captura"]
                )

                if (
                    tempo_confirmado >= TEMPO_CONFIRMACAO_CAPTURA
                    and tempo_desde_ultima_foto >= TEMPO_ESPERA_CAPTURA
                ):

                    nome_foto = datetime.now().strftime(
                        "ocorrencia_%Y-%m-%d_%H-%M-%S-%f.jpg"
                    )

                    caminho_foto = os.path.join(
                        PASTA_SALVOS,
                        nome_foto
                    )

                    sucesso = cv2.imwrite(
                        caminho_foto,
                        frame
                    )

                    if sucesso:

                        conexao = sqlite3.connect(CAMINHO_BANCO)
                        cursor = conexao.cursor()

                        try:
                            cursor.execute("""
                                INSERT INTO ocorrencias (
                                    data_hora,
                                    tipo,
                                    foto,
                                    usuario_id
                                )
                                VALUES (?, ?, ?, ?)
                            """, (
                                datetime.now().strftime(
                                    "%Y-%m-%d %H:%M:%S"
                                ),
                                "Pessoa na área restrita",
                                caminho_foto,
                                usuario_id
                            ))

                            conexao.commit()

                            estado["pessoa_capturada"] = True
                            estado["ultima_captura"] = agora
                            nova_ocorrencia = True

                            print("")
                            print("PESSOA NA ÁREA RESTRITA!")
                            print("FOTOGRAFIA CAPTURADA!")
                            print(f"Foto: {caminho_foto}")

                        except Exception:
                            if os.path.isfile(caminho_foto):
                                os.remove(caminho_foto)

                            raise

                        finally:
                            conexao.close()

                    else:
                        print("Não foi possível salvar a fotografia.")

            else:

                if estado["pessoa_capturada"]:
                    print("Pessoa saiu da área restrita.")

                estado["inicio_presenca_risco"] = None
                estado["pessoa_capturada"] = False

            pessoa_capturada = estado["pessoa_capturada"]

        # ======================================
        # DEFINE O STATUS DO SISTEMA
        # ======================================

        if riscos > 0:
            status = "ALERTA: AREA DE RISCO"
        else:
            status = "SISTEMA NORMAL"

        # ======================================
        # ENVIA O RESULTADO PARA A INTERFACE
        # ======================================

        return jsonify({
            "pessoas": pessoas,
            "riscos": riscos,
            "status": status,
            "capturado": pessoa_capturada,
            "nova_ocorrencia": nova_ocorrencia,
            "deteccoes": deteccoes,
            "area": {
                "x": area_inicio_x,
                "y": area_inicio_y,
                "largura": largura - area_inicio_x,
                "altura": area_fim_y - area_inicio_y
            }
        })

    except Exception as erro:

        # Mostra o erro real no terminal para facilitar
        # a identificação de problemas durante os testes.
        print("ERRO DURANTE A DETECÇÃO:")
        print(erro)

        return jsonify({
            "erro": "Erro durante o processamento da imagem."
        }), 500


# ==========================================
# TRATAMENTO DE ARQUIVOS MUITO GRANDES
# ==========================================

@app.errorhandler(413)
def arquivo_muito_grande(erro):

    return jsonify({
        "erro": "A imagem enviada ultrapassa o limite de 10 MB."
    }), 413


# ==========================================
# INICIALIZAÇÃO DO SERVIDOR
# ==========================================

if __name__ == "__main__":

    print("")
    print("====================================")
    print("           WORKGUARD AI")
    print("====================================")

    print("Servidor iniciado!")

    print("")
    print("LOGIN:")
    print("http://127.0.0.1:5000/login")

    print("")
    print("CADASTRO:")
    print("http://127.0.0.1:5000/cadastro")

    print("")
    print("PAINEL:")
    print("http://127.0.0.1:5000/")

    print("")
    print("BANCO DE DADOS:")
    print(CAMINHO_BANCO)

    print("")
    print("FOTOGRAFIAS:")
    print(PASTA_SALVOS)

    print("")
    print("====================================")

    # Inicia o servidor Flask.
    # use_reloader=False evita carregar o YOLO novamente
    # por causa do recarregamento automático do Flask.
    app.run(
        host="0.0.0.0",
        port=5000,
        debug=False,
        use_reloader=False
    )
