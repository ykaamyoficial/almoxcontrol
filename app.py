from flask import Flask, render_template, request, redirect, url_for, flash, jsonify, send_from_directory, Response
import sqlite3
import os
import sys
import base64
from datetime import datetime
from functools import wraps

# ================= PYINSTALLER COMPAT =================
if getattr(sys, 'frozen', False):
    BASE_PATH = sys._MEIPASS
else:
    BASE_PATH = os.path.dirname(os.path.abspath(__file__))

app = Flask(__name__,
            template_folder=os.path.join(BASE_PATH, 'templates'),
            static_folder=os.path.join(BASE_PATH, 'static'))
app.secret_key = os.environ.get("SECRET_KEY", "almoxarifado_secret_2024")

# Aumenta limite para aceitar fotos + assinaturas em base64 (5 MB)
app.config['MAX_CONTENT_LENGTH'] = 5 * 1024 * 1024

# ================= CAMINHO DOS DADOS =================
# No Render: DATA_DIR=/var/data/almoxarifado (definido nas env vars)
# Local: usa AppData como antes
APP_DIR = os.environ.get(
    "DATA_DIR",
    os.path.join(os.path.expanduser("~"), "AppData", "Local", "Almoxarifado")
)
os.makedirs(APP_DIR, exist_ok=True)

UPLOAD_FOLDER = os.path.join(APP_DIR, "fotos")
os.makedirs(UPLOAD_FOLDER, exist_ok=True)

# ================= AUTENTICAÇÃO =================
def verificar_senha(f):
    @wraps(f)
    def decorada(*args, **kwargs):
        # Se APP_SENHA não estiver definida, não exige senha (uso local)
        senha_env = os.environ.get("APP_SENHA", "")
        if not senha_env:
            return f(*args, **kwargs)
        auth = request.authorization
        if not auth or auth.password != senha_env:
            return Response(
                "Acesso negado. Informe usuário e senha.",
                401,
                {"WWW-Authenticate": 'Basic realm="AlmoxControl"'}
            )
        return f(*args, **kwargs)
    return decorada

# ================= BANCO =================
def conectar():
    db_path = os.path.join(APP_DIR, "banco.db")
    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row
    return conn

def criar_banco():
    conn = conectar()
    c = conn.cursor()

    c.execute("""
    CREATE TABLE IF NOT EXISTS ferramentas (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        nome TEXT NOT NULL,
        codigo TEXT,
        categoria TEXT,
        localizacao TEXT,
        quantidade INTEGER DEFAULT 0,
        ativo INTEGER DEFAULT 1,
        criado_em TEXT DEFAULT (datetime('now','localtime'))
    )
    """)

    c.execute("""
    CREATE TABLE IF NOT EXISTS funcionarios (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        nome TEXT NOT NULL,
        matricula TEXT,
        setor TEXT,
        telefone TEXT,
        ativo INTEGER DEFAULT 1,
        criado_em TEXT DEFAULT (datetime('now','localtime'))
    )
    """)

    c.execute("""
    CREATE TABLE IF NOT EXISTS movimentacoes (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        ferramenta_id INTEGER NOT NULL,
        funcionario_id INTEGER,
        funcionario_nome TEXT,
        tipo TEXT NOT NULL,
        quantidade INTEGER DEFAULT 1,
        observacao TEXT,
        estado_devolucao TEXT,
        data TEXT DEFAULT (datetime('now','localtime')),
        foto TEXT,
        devolvido INTEGER DEFAULT 0,
        FOREIGN KEY (ferramenta_id) REFERENCES ferramentas(id),
        FOREIGN KEY (funcionario_id) REFERENCES funcionarios(id)
    )
    """)

    conn.commit()
    conn.close()

criar_banco()

# ================= HELPERS =================
def column_exists(conn, table, column):
    cols = [row[1] for row in conn.execute(f"PRAGMA table_info({table})").fetchall()]
    return column in cols

def migrar_banco():
    conn = conectar()
    c = conn.cursor()

    migracoes = [
        ("movimentacoes", "devolvido",                      "INTEGER DEFAULT 0"),
        ("movimentacoes", "saida_id",                       "INTEGER"),
        ("movimentacoes", "assinatura_saida",               "TEXT"),
        ("movimentacoes", "foto_confirmacao_saida",         "TEXT"),
        ("movimentacoes", "assinatura_devolucao",           "TEXT"),
        ("movimentacoes", "foto_confirmacao_devolucao",     "TEXT"),
    ]

    for table, col, typedef in migracoes:
        if not column_exists(conn, table, col):
            try:
                c.execute(f"ALTER TABLE {table} ADD COLUMN {col} {typedef}")
            except Exception:
                pass

    conn.commit()
    conn.close()

migrar_banco()

# ================= ROTA PARA FOTOS =================
@app.route('/fotos/<filename>')
@verificar_senha
def fotos(filename):
    return send_from_directory(UPLOAD_FOLDER, filename)

# ================= UPLOAD DE IMAGEM VIA AJAX =================
@app.route('/upload_imagem', methods=['POST'])
@verificar_senha
def upload_imagem():
    try:
        data = request.get_json(force=True)
        imagem_b64 = data.get('imagem', '')
        if not imagem_b64:
            return jsonify({'erro': 'Imagem vazia'}), 400
        if ',' in imagem_b64:
            imagem_b64 = imagem_b64.split(',', 1)[1]
        img_bytes = base64.b64decode(imagem_b64)
        if len(img_bytes) > 3 * 1024 * 1024:
            return jsonify({'erro': 'Imagem muito grande (máx 3MB)'}), 400
        ts = datetime.now().strftime('%Y%m%d_%H%M%S_%f')
        nome = f"img_{ts}.jpg"
        caminho = os.path.join(UPLOAD_FOLDER, nome)
        with open(caminho, 'wb') as f:
            f.write(img_bytes)
        return jsonify({'nome': nome})
    except Exception as e:
        return jsonify({'erro': str(e)}), 500

# ================= HOME =================
@app.route('/')
@verificar_senha
def index():
    conn = conectar()

    saidas = conn.execute("""
        SELECT m.id, f.nome as ferramenta, m.funcionario_nome, m.quantidade, m.data, m.observacao, m.foto
        FROM movimentacoes m
        JOIN ferramentas f ON f.id = m.ferramenta_id
        WHERE m.tipo='saida' AND m.devolvido=0
        ORDER BY m.data DESC
    """).fetchall()

    total_ferramentas  = conn.execute("SELECT COUNT(*) FROM ferramentas WHERE ativo=1").fetchone()[0]
    total_funcionarios = conn.execute("SELECT COUNT(*) FROM funcionarios WHERE ativo=1").fetchone()[0]
    total_saidas       = conn.execute("SELECT COUNT(*) FROM movimentacoes WHERE tipo='saida' AND devolvido=0").fetchone()[0]
    total_movim        = conn.execute("SELECT COUNT(*) FROM movimentacoes").fetchone()[0]

    conn.close()

    return render_template("index.html", saidas=saidas,
                           total_ferramentas=total_ferramentas,
                           total_funcionarios=total_funcionarios,
                           total_saidas=total_saidas,
                           total_movim=total_movim)

# ================= FERRAMENTAS =================
@app.route('/ferramentas', methods=['GET', 'POST'])
@verificar_senha
def ferramentas():
    conn = conectar()

    if request.method == 'POST':
        nome        = request.form.get('nome', '').strip()
        codigo      = request.form.get('codigo', '').strip()
        categoria   = request.form.get('categoria', '').strip()
        localizacao = request.form.get('localizacao', '').strip()
        quantidade  = request.form.get('quantidade', '0')

        if not nome:
            flash("Nome obrigatório!", "error")
            return redirect(url_for('ferramentas'))

        try:
            qtd = int(quantidade)
        except ValueError:
            qtd = 0

        conn.execute(
            "INSERT INTO ferramentas (nome, codigo, categoria, localizacao, quantidade) VALUES (?,?,?,?,?)",
            (nome, codigo, categoria, localizacao, qtd)
        )
        conn.commit()
        flash("Cadastrado!", "success")
        return redirect(url_for('ferramentas'))

    busca = request.args.get('busca', '').strip()
    if busca:
        lista = conn.execute(
            "SELECT * FROM ferramentas WHERE ativo=1 AND (nome LIKE ? OR codigo LIKE ?)",
            (f'%{busca}%', f'%{busca}%')
        ).fetchall()
    else:
        lista = conn.execute("SELECT * FROM ferramentas WHERE ativo=1").fetchall()
    conn.close()

    return render_template("ferramentas.html", ferramentas=lista, busca=busca)

# ================= MOVIMENTAÇÃO =================
@app.route('/movimentar', methods=['GET', 'POST'])
@verificar_senha
def movimentar():
    conn = conectar()

    ferramentas_lista = conn.execute("SELECT * FROM ferramentas WHERE quantidade > 0 AND ativo=1").fetchall()
    funcionarios_lista = conn.execute("SELECT * FROM funcionarios WHERE ativo=1 ORDER BY nome").fetchall()

    if request.method == 'POST':
        ferramenta_id    = request.form.get('ferramenta')
        funcionario_id   = request.form.get('funcionario') or None
        funcionario_nome = request.form.get('funcionario_nome', '').strip()
        observacao       = request.form.get('observacao', '').strip()
        assinatura_saida = request.form.get('assinatura_saida', '')
        foto_saida       = request.form.get('foto_saida_nome', '') or request.form.get('foto_saida', '')

        try:
            quantidade = int(request.form.get('quantidade', 1))
        except ValueError:
            flash("Quantidade inválida!", "error")
            return redirect(url_for('movimentar'))

        if funcionario_id:
            func = conn.execute("SELECT nome FROM funcionarios WHERE id=?", (funcionario_id,)).fetchone()
            if func:
                funcionario_nome = func['nome']

        ferramenta = conn.execute("SELECT * FROM ferramentas WHERE id=?", (ferramenta_id,)).fetchone()

        if not ferramenta:
            flash("Ferramenta não encontrada!", "error")
            return redirect(url_for('movimentar'))

        if quantidade > ferramenta["quantidade"]:
            flash("Estoque insuficiente!", "error")
            return redirect(url_for('movimentar'))

        # Transação explícita para evitar corrida de condição
        with conn:
            conn.execute("UPDATE ferramentas SET quantidade = quantidade - ? WHERE id=?", (quantidade, ferramenta_id))
            conn.execute("""
                INSERT INTO movimentacoes
                    (ferramenta_id, funcionario_id, funcionario_nome, tipo, quantidade,
                     observacao, devolvido, assinatura_saida, foto_confirmacao_saida)
                VALUES (?,?,?,?,?,?,0,?,?)
            """, (ferramenta_id, funcionario_id, funcionario_nome, 'saida',
                  quantidade, observacao, assinatura_saida, foto_saida))

        conn.close()
        flash("Saída registrada!", "success")
        return redirect(url_for('index'))

    conn.close()
    return render_template("movimentar.html", ferramentas=ferramentas_lista, funcionarios=funcionarios_lista)

# ================= EXCLUIR FERRAMENTA =================
@app.route('/ferramentas/excluir/<int:id>', methods=['POST'])
@verificar_senha
def excluir_ferramenta(id):
    conn = conectar()
    conn.execute("UPDATE ferramentas SET ativo=0 WHERE id=?", (id,))
    conn.commit()
    conn.close()
    flash("Ferramenta removida!", "success")
    return redirect(url_for('ferramentas'))

# ================= FUNCIONÁRIOS =================
@app.route('/funcionarios', methods=['GET', 'POST'])
@verificar_senha
def funcionarios():
    conn = conectar()

    if request.method == 'POST':
        nome      = request.form.get('nome', '').strip()
        matricula = request.form.get('matricula', '').strip()
        setor     = request.form.get('setor', '').strip()
        telefone  = request.form.get('telefone', '').strip()

        if not nome:
            flash("Nome obrigatório!", "error")
            return redirect(url_for('funcionarios'))

        conn.execute(
            "INSERT INTO funcionarios (nome, matricula, setor, telefone) VALUES (?,?,?,?)",
            (nome, matricula, setor, telefone)
        )
        conn.commit()
        flash("Funcionário cadastrado!", "success")
        return redirect(url_for('funcionarios'))

    lista = conn.execute("SELECT * FROM funcionarios WHERE ativo=1 ORDER BY nome").fetchall()
    conn.close()
    return render_template("funcionarios.html", funcionarios=lista)

@app.route('/funcionarios/excluir/<int:id>', methods=['POST'])
@verificar_senha
def excluir_funcionario(id):
    conn = conectar()
    conn.execute("UPDATE funcionarios SET ativo=0 WHERE id=?", (id,))
    conn.commit()
    conn.close()
    flash("Funcionário removido!", "success")
    return redirect(url_for('funcionarios'))

# ================= HISTÓRICO =================
@app.route('/controle')
@verificar_senha
def controle():
    conn = conectar()
    filtro_busca = request.args.get('busca', '').strip()
    filtro_tipo  = request.args.get('tipo', '').strip()
    filtro_data  = request.args.get('data', '').strip()

    query = """
        SELECT m.id, m.tipo, f.nome as ferramenta, f.codigo, m.funcionario_nome,
               m.quantidade, m.data, m.estado_devolucao, m.observacao, m.foto,
               m.assinatura_saida, m.foto_confirmacao_saida,
               m.assinatura_devolucao, m.foto_confirmacao_devolucao
        FROM movimentacoes m
        JOIN ferramentas f ON f.id = m.ferramenta_id
        WHERE 1=1
    """
    params = []

    if filtro_busca:
        query += " AND (f.nome LIKE ? OR m.funcionario_nome LIKE ?)"
        params += [f'%{filtro_busca}%', f'%{filtro_busca}%']

    if filtro_tipo:
        query += " AND m.tipo = ?"
        params.append(filtro_tipo)

    if filtro_data:
        query += " AND DATE(m.data) = ?"
        params.append(filtro_data)

    query += " ORDER BY m.data DESC"

    dados = conn.execute(query, params).fetchall()
    conn.close()

    return render_template("controle.html", dados=dados,
                           filtro_busca=filtro_busca, filtro_tipo=filtro_tipo,
                           filtro_data=filtro_data)

# ================= DEVOLUÇÃO =================
@app.route('/devolver/<int:id>', methods=['POST'])
@verificar_senha
def devolver(id):
    conn = conectar()
    c = conn.cursor()

    estado               = request.form.get('estado', '')
    observacao           = request.form.get('observacao', '').strip()
    assinatura_devolucao = request.form.get('assinatura_devolucao', '')
    foto_devolucao_nome  = request.form.get('foto_devolucao_nome', '') or request.form.get('foto_devolucao', '')

    # Suporte legado: upload direto de arquivo
    foto_nome = foto_devolucao_nome
    if not foto_nome and 'foto' in request.files:
        foto = request.files['foto']
        if foto.filename != "":
            ext = foto.filename.split('.')[-1]
            foto_nome = f"{datetime.now().timestamp()}.{ext}"
            foto.save(os.path.join(UPLOAD_FOLDER, foto_nome))

    # Busca apenas movimentações ainda não devolvidas (evita devolução dupla)
    movimento = c.execute(
        "SELECT ferramenta_id, quantidade FROM movimentacoes WHERE id=? AND devolvido=0",
        (id,)
    ).fetchone()

    if not movimento:
        flash("Movimentação não encontrada ou já devolvida!", "error")
        conn.close()
        return redirect(url_for('index'))

    ferramenta_id, qtd = movimento["ferramenta_id"], movimento["quantidade"]

    with conn:
        c.execute("UPDATE ferramentas SET quantidade = quantidade + ? WHERE id=?", (qtd, ferramenta_id))
        c.execute("""
            UPDATE movimentacoes
            SET devolvido=1,
                estado_devolucao=?,
                observacao=COALESCE(NULLIF(?, ''), observacao),
                foto=NULLIF(?, ''),
                assinatura_devolucao=?,
                foto_confirmacao_devolucao=?
            WHERE id=? AND devolvido=0
        """, (estado, observacao, foto_nome, assinatura_devolucao, foto_devolucao_nome, id))

    conn.close()
    flash("Devolvido!", "success")
    return redirect(url_for('index'))

# ================= RUN =================
if __name__ == "__main__":
    port = int(os.environ.get("PORT", 5000))
    app.run(host="0.0.0.0", port=port, debug=False)
