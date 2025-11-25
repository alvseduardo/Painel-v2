import streamlit as st
from datetime import date, datetime
import pandas as pd
import pymysql
import os
from dotenv import load_dotenv

env_path = os.path.join(os.path.dirname(os.path.abspath(__file__)), '.env')
load_dotenv(dotenv_path=env_path)

def conectar_mysql():
    try:
        conn = pymysql.connect(
            host=os.getenv('host'),
            user=os.getenv('user'),
            password=os.getenv('password'),
            database=os.getenv('database'),
            port=int(os.getenv('port')),
            connect_timeout=30
            )
        return conn
    
    except pymysql.Error as err:
        print(f"Erro ao se conectar ao MySQL: {err}")
        st.error(f"Erro de Conexão com o Banco de Dados: {err}") 
        return None
    except Exception as e:
        print(f"Um erro inesperado ocorreu: {e}")
        st.error(f"Um erro inesperado ocorreu: {e}")
        return None

@st.cache_data(ttl=3600)
def carregar_todos_produtos():
    conn = conectar_mysql()
    if conn is None:
        return []

    sql = """
        SELECT 
            cad_mercador.CODIGOINT,
            cad_mercador.DESCRICAO,
            for_forneced.temtroca,
            for_listapre.bloqueiodetroca
        FROM cad_mercador
        INNER JOIN for_forneced ON cad_mercador.codfornprincipal = for_forneced.Codigo
        LEFT JOIN for_listapre ON cad_mercador.CODIGOINT = for_listapre.CODIGOINT
            AND for_listapre.CODIGOFORNEC = cad_mercador.codfornprincipal
        WHERE cad_mercador.ltMix IN ('A', 'R', 'S')
        ORDER BY cad_mercador.DESCRICAO
    """
    
    try:
        with conn.cursor() as cursor:
            cursor.execute(sql)
            results = cursor.fetchall()
            
            produtos = []
            for result in results:
                codigoint = result[0]
                descricao = result[1]
                tem_troca_val = result[2]
                bloqueio_troca_val = result[3]
                
                status_troca_str = ""
                if tem_troca_val == -1 and bloqueio_troca_val == 0:
                    status_troca_str = "Sim"
                elif (tem_troca_val == -1 and bloqueio_troca_val == -1) or \
                     (tem_troca_val == 0 and bloqueio_troca_val == -1) or \
                     (tem_troca_val == 0 and bloqueio_troca_val == 0):
                    status_troca_str = "Não"
                
                produtos.append((codigoint, descricao, status_troca_str))
            
            return produtos
    
    except pymysql.Error as err:
        st.error(f"Erro ao carregar produtos: {err}")
        return []
    finally:
        if conn:
            conn.close()

def produto_selecionado_callback(index_linha):

    selected_index = st.session_state[f"select_produto_{index_linha}"]
    
    if selected_index is not None:
        codigoint, status_troca = st.session_state.produtos_cache[selected_index]
        
        st.session_state[f"codigo_{index_linha}"] = codigoint
        st.session_state[f"troca_{index_linha}"] = status_troca

st.set_page_config(
    page_title="Solicitação de Preços",
    page_icon="meu_icone.png", 
    layout="wide"
)

col1, col2 = st.columns([1, 8])

with col1:
    st.image("meu_icone.png", width=100)
    
with col2:
    st.markdown("<h1 style='display:flex;align-items:center;'>Solicitação de Preços</h1>", unsafe_allow_html=True)
st.divider()
col_user1, col_user2 = st.columns(2)

with col_user1:
    user_solicit = st.text_input("Usuário Solicitante", key="user_solicit", placeholder="Digite seu usuário")
with col_user2:
    loja = st.text_input("Loja", key="loja", placeholder="Digite o código da loja")
st.divider()

if "produtos" not in st.session_state:
    st.session_state.produtos = []

if "produtos_cache" not in st.session_state:
    with st.spinner("Carregando lista completa de produtos..."):
        st.session_state.produtos_cache = carregar_todos_produtos()

def adicionar_linha():
    st.session_state.produtos.append({
        "Código": "",
        "Quantidade": 0,
        "Validade": date.today(),
        "Tem troca?": ""
    })

for i, produto in enumerate(st.session_state.produtos):
    col1, col2, col3, col4 = st.columns([4, 1, 2, 1])
    
    with col1:
        if st.session_state.produtos_cache:
            labels = [f"{r[0]} - {r[1]}" for r in st.session_state.produtos_cache]
            
            st.selectbox(
                "Selecione a mercadoria",
                key=f"select_produto_{i}",
                options=list(range(len(st.session_state.produtos_cache))),
                format_func=lambda i: labels[i],
                index=None,
                placeholder="Digite para buscar produto...",
                on_change=produto_selecionado_callback,
                args=(i,)
            )
        else:
            st.error("Erro ao carregar produtos")
    
    with col2:
        produto["Quantidade"] = st.number_input("Qtd", min_value=0, step=1, key=f"qtd_{i}")
    
    with col3:
        produto["Validade"] = st.date_input(
            "Validade", 
            key=f"val_{i}", 
            min_value=date.today(),
            format="DD/MM/YYYY"
        )
    
    with col4:
        produto["Tem troca?"] = st.text_input(
            "Tem troca?", 
            key=f"troca_{i}",
            disabled=True
        )
    
    produto["Código"] = st.session_state.get(f"codigo_{i}", "")

st.button("➕ Adicionar produto", on_click=adicionar_linha)

def inserir_dados_no_banco(produtos_para_salvar, usuario, loja):
    if not produtos_para_salvar:
        st.warning("Nenhuma dado válido para salvar.")
        return False
        
    conn = conectar_mysql()
    if conn is None:
        st.error("Falha ao conectar ao banco para salvar.")
        return False

    sql = """
        INSERT INTO app_rebaixe_diar (
            loja, 
            codigoint, 
            qtde_venc, 
            validade, 
            dt_solicit, 
            user_solicit
        ) 
        VALUES (%s, %s, %s, %s, %s, %s)
    """

    dados_para_inserir = []
    
    dt_solicitacao_atual = datetime.now() 
    
    for produto in produtos_para_salvar:
        dados_para_inserir.append((
            loja,
            produto["Código"],
            produto["Quantidade"],
            produto["Validade"],
            dt_solicitacao_atual,
            usuario
        ))

    try:
        with conn.cursor() as cursor:
            cursor.executemany(sql, dados_para_inserir)
        
        conn.commit()
        return True

    except pymysql.Error as err:
        conn.rollback()
        st.error(f"Erro ao salvar no banco de dados: {err}")
        print(f"Erro no INSERT: {err}")
        return False
    
    finally:
        if conn:
            conn.close()

if st.button("💾 Salvar"):
    
    usuario_atual = st.session_state.get('user_solicit')
    loja_atual = st.session_state.get('loja')

    if not usuario_atual or not loja_atual:
        st.error("❌ Por favor, preencha os campos 'Usuário Solicitante' e 'Loja' antes de salvar.")
    else:
        produtos_para_salvar = [
            p for p in st.session_state.produtos 
            if p["Código"]
        ]

        if not produtos_para_salvar:
            st.warning("Nenhum produto válido na lista para salvar.")
        else:
            sucesso = inserir_dados_no_banco(produtos_para_salvar, usuario_atual, loja_atual)
            
            if sucesso:
                st.success(f"✅ {len(produtos_para_salvar)} produto(s) salvo(s) com sucesso!")
                df_display = pd.DataFrame(st.session_state.produtos)
                
            else:
                st.error("❌ Falha ao salvar os produtos no banco de dados.")