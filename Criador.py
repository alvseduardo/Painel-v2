import streamlit as st
import pymysql
import os
import pandas as pd
from datetime import datetime, timedelta
from dotenv import load_dotenv
import math
import requests

st.set_page_config(
    page_title="Visualizar Solicitações",
    layout="wide"
)

env_path = os.path.join(os.path.dirname(os.path.abspath(__file__)), '.env')
load_dotenv(dotenv_path=env_path)

def buscar_precos_planilha_publica():
    try:
        url = os.getenv('link')
        
        response = requests.get(url)
        response.raise_for_status()
        
        df_planilha = pd.read_csv(pd.io.common.BytesIO(response.content))
        precos_planilha = {}
        colunas = df_planilha.columns.tolist()
        coluna_codigo = None
        coluna_preco = None
        
        for coluna in colunas:
            if 'código' in coluna.lower() or 'codigo' in coluna.lower():
                coluna_codigo = coluna
            elif 'preço' in coluna.lower() or 'preco' in coluna.lower():
                coluna_preco = coluna
        
        if coluna_codigo and coluna_preco:
            for _, linha in df_planilha.iterrows():
                codigo = str(linha[coluna_codigo]).strip().zfill(7)
                preco_str = str(linha[coluna_preco]).replace(',', '.').strip()
                
                try:
                    preco = float(preco_str)
                    precos_planilha[codigo] = preco
                except (ValueError, TypeError):
                    continue
        return precos_planilha
        
    except Exception as e:
        st.warning(f"Erro ao buscar preços da planilha: {e}. Usando apenas regra normal.")
        return {}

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
        st.error(f"Erro de Conexão com o Banco de Dados: {err}") 
        return None
    except Exception as e:
        st.error(f"Erro inesperado na conexão: {e}")
        return None

def arredondar_para_9_centavos(preco):
    if preco is None or preco <= 0:
        return 0.0
    try:
        centavos_bruto = preco * 100
        dezenas = math.floor(centavos_bruto / 10)
        centavos_arredondado = (dezenas * 10) + 9
        return centavos_arredondado / 100.0
    except Exception as e:
        st.error(f"Erro ao arredondar {preco}: {e}")
        return 0.0

def calcular_preco_sugerido(codigoint, vendaloja_num, fat_limite_num, precos_planilha):
    codigo_formatado = str(codigoint).strip().zfill(7)
    
    if codigo_formatado in precos_planilha:
        preco_planilha = precos_planilha[codigo_formatado]
        return preco_planilha
    
    preco_bruto = vendaloja_num * (1 - (fat_limite_num / 100))
    preco_arredondado = arredondar_para_9_centavos(preco_bruto)
    
    return preco_arredondado

def get_nome_dia_portugues(data):
    dias = {
        0: 'SEGUNDA',
        1: 'TERÇA', 
        2: 'QUARTA',
        3: 'QUINTA',
        4: 'SEXTA',
        5: 'SÁBADO',
        6: 'DOMINGO'
    }
    return dias[data.weekday()]

def formatar_data_brasileira(data):
    return data.strftime('%d/%m')

def buscar_vendas_ultimos_8_dias(loja_id, codigoint):
    conn = conectar_mysql()
    if conn is None:
        return {}
    
    hoje = datetime.now().date()
    oito_dias_atras = hoje - timedelta(days=7)
    
    try:
        sql = """
            SELECT 
                DtMovimento,
                SUM(Quantidade) as Quantidade,
                CASE 
                    WHEN SUM(Quantidade) > 0 THEN SUM(Venda) / SUM(Quantidade)
                    ELSE 0 
                END as Preco_Medio
            FROM sig_captura 
            WHERE SiglaLoja = %s 
                AND CODIGOINT = %s
                AND DtMovimento BETWEEN %s AND %s
            GROUP BY DtMovimento
            ORDER BY DtMovimento DESC
        """
        
        df_vendas = pd.read_sql(sql, conn, params=(loja_id, codigoint, oito_dias_atras, hoje))
        
        vendas_por_dia = {}
        
        data_atual = oito_dias_atras
        while data_atual <= hoje:
            nome_dia = get_nome_dia_portugues(data_atual)
            data_formatada = formatar_data_brasileira(data_atual)
            vendas_por_dia[f"{nome_dia} {data_formatada}"] = "0.00 / 0"
            data_atual += timedelta(days=1)
        
        for _, row in df_vendas.iterrows():
            data = row['DtMovimento']
            if isinstance(data, str):
                data = datetime.strptime(data, '%Y-%m-%d').date()
            nome_dia = get_nome_dia_portugues(data)
            data_formatada = formatar_data_brasileira(data)
            quantidade = int(row['Quantidade'])
            preco_medio = round(float(row['Preco_Medio']), 2)
            
            vendas_por_dia[f"{nome_dia} {data_formatada}"] = f"{preco_medio:.2f} / {quantidade}"
        
        return vendas_por_dia
        
    except Exception as e:
        st.error(f"Erro ao buscar vendas para {codigoint}: {e}")
        hoje = datetime.now().date()
        oito_dias_atras = hoje - timedelta(days=7)
        
        vendas_por_dia = {}
        data_atual = oito_dias_atras
        while data_atual <= hoje:
            nome_dia = get_nome_dia_portugues(data_atual)
            data_formatada = formatar_data_brasileira(data_atual)
            vendas_por_dia[f"{nome_dia} {data_formatada}"] = "0.00 / 0"
            data_atual += timedelta(days=1)
            
        return vendas_por_dia
    finally:
        if conn:
            conn.close()

@st.cache_data(ttl=60)
def buscar_solicitacoes(loja_id):
    agora = datetime.now()
    ontem = agora - timedelta(days=1)
    inicio_periodo = ontem.replace(hour=12, minute=0, second=0, microsecond=0)
    
    conn = conectar_mysql()
    if conn is None:
        return pd.DataFrame(), [] 

    nome_tabela_preco_loja = f"cad_mercador{loja_id}" 
    
    sql = f"""
        SELECT
            t1.id AS 'ID_Solicitacao',  
            t1.codigoint AS 'Código',
            t2.DESCRICAO AS 'Descrição',
            t2.GRUPOMERC AS 'Grupo',
            t1.qtde_venc AS 'Quantidade',
            DATE(t1.validade) AS 'Validade',
            t4_loja.VENDALOJA,
            t3.fat_limite_etq_rebaixe
        FROM 
            app_rebaixe_diar AS t1
        LEFT JOIN 
            cad_mercador AS t2 ON t1.codigoint = t2.CODIGOINT
        LEFT JOIN 
            cad_secaooper AS t3 ON t2.SECAOOPE = t3.SecaoOper
        LEFT JOIN 
            {nome_tabela_preco_loja} AS t4_loja ON t1.codigoint = t4_loja.CODIGOINT
        WHERE
            t1.loja = %s
            AND t1.dt_solicit BETWEEN %s AND %s
        ORDER BY t1.dt_solicit DESC
    """
    
    try:
        df = pd.read_sql(sql, conn, params=(loja_id, inicio_periodo, agora))
        
        if df.empty:
            st.info("Nenhuma solicitação encontrada (SQL executado com sucesso).")
            return df, []
            
        df['Validade'] = pd.to_datetime(df['Validade'], errors='coerce').dt.date
            
        df['VENDALOJA_num'] = pd.to_numeric(
            df['VENDALOJA'].astype(str).str.replace(',', '.'), 
            errors='coerce'
        ).fillna(0)

        df['fat_limite_num'] = pd.to_numeric(
            df['fat_limite_etq_rebaixe'], 
            errors='coerce'
        ).fillna(0)

        precos_planilha = buscar_precos_planilha_publica()
        
        df['PRECO_SUGERIDO'] = df.apply(
            lambda row: calcular_preco_sugerido(
                row['Código'], 
                row['VENDALOJA_num'], 
                row['fat_limite_num'],
                precos_planilha
            ), 
            axis=1
        )
        
        df['Preço Original'] = df['VENDALOJA_num']
        
        dados_vendas = []
        for _, row in df.iterrows():
            vendas = buscar_vendas_ultimos_8_dias(loja_id, row['Código'])
            dados_vendas.append(vendas)
        
        hoje = datetime.now().date()
        oito_dias_atras = hoje - timedelta(days=7)
        
        dias_ordenados = []
        data_atual = oito_dias_atras
        while data_atual <= hoje:
            nome_dia = get_nome_dia_portugues(data_atual)
            data_formatada = formatar_data_brasileira(data_atual)
            dias_ordenados.append(f"{nome_dia} {data_formatada}")
            data_atual += timedelta(days=1)
        
        for dia in dias_ordenados:
            df[f'Vendas_{dia}'] = [vendas.get(dia, "0.00 / 0") for vendas in dados_vendas]
        
        df['Margem'] = df.apply(
            lambda row: buscar_margem_sql(row['Código'], row['PRECO_SUGERIDO']),
            axis=1
        )
        
        return df, dias_ordenados
        
    except pymysql.err.ProgrammingError as e:
        st.error(f"Erro de SQL: A tabela '{nome_tabela_preco_loja}' existe? (Erro: {e})")
        return pd.DataFrame(), []
    except Exception as e:
        st.error(f"Erro ao buscar dados: {e}")
        return pd.DataFrame(), []
    finally:
        if conn:
            conn.close()

def buscar_margem_sql(codigoint, preco_venda):
    if preco_venda is None or preco_venda <= 0:
        return 0.0
        
    conn = conectar_mysql()
    if conn is None:
        st.error("Erro de conexão ao buscar margem.")
        return 0.0

    try:
        with conn.cursor() as cursor:
            sql = "SELECT margem_calc(%s, 'P', %s)"
            cursor.execute(sql, (str(codigoint), float(preco_venda)))
            result = cursor.fetchone()
            
            if result and result[0] is not None:
                return float(result[0])
            else:
                return 0.0
                
    except Exception as e:
        st.error(f"Erro ao calcular margem para {codigoint} (Preço: {preco_venda}): {e}")
        return 0.0
    finally:
        if conn:
            conn.close()

def criar_promocoes(loja_id, df_produtos):
    if df_produtos.empty:
        st.error("Nenhum produto para criar promoções")
        return
    
    hoje = datetime.now().date()
    amanha = hoje + timedelta(days=1)
    
    grupos_especiais = ['261', '272', '273', '271']
    
    produtos_promo1 = []
    produtos_promo2 = []
    produtos_promo3 = []
    

    df_produtos['Validade'] = pd.to_datetime(df_produtos['Validade'], errors='coerce').dt.date
    
    produtos_grupos_especiais = df_produtos[df_produtos['Grupo'].astype(str).isin(grupos_especiais)]
    produtos_restantes = df_produtos[~df_produtos['Grupo'].astype(str).isin(grupos_especiais)]
    
    for _, produto in produtos_grupos_especiais.iterrows():
        produtos_promo3.append(produto)
    
    for _, produto in produtos_restantes.iterrows():
        if pd.notna(produto['Validade']):
            try:
                dias_para_vencer = (produto['Validade'] - hoje).days
                
                if dias_para_vencer <= 2:
                    produtos_promo1.append(produto)
                elif 3 <= dias_para_vencer <= 15:
                    produtos_promo2.append(produto)
            except (TypeError, ValueError) as e:
                st.warning(f"Erro ao calcular validade do produto {produto['Código']}: {e}")
                produtos_promo2.append(produto)
    
    promocoes = []
    
    if produtos_promo1:
        promocoes.append({
            'descricao': 'AÇÃO COPP',
            'data_inicio': hoje,
            'data_fim': hoje,
            'lojas': loja_id,
            'finalidade': 'V',
            'produtos': produtos_promo1
        })
    
    if produtos_promo2:
        promocoes.append({
            'descricao': 'AÇÃO COPP',
            'data_inicio': hoje,
            'data_fim': amanha,
            'lojas': loja_id,
            'finalidade': 'V',
            'produtos': produtos_promo2
        })
    
    if produtos_promo3:
        promocoes.append({
            'descricao': 'AÇÃO COPP',
            'data_inicio': hoje,
            'data_fim': hoje,
            'lojas': loja_id,
            'finalidade': 'X',
            'produtos': produtos_promo3
        })
    
    return promocoes

def enviar_para_banco(promocoes):
    conn = conectar_mysql()
    if conn is None:
        st.error("Erro de conexão ao enviar promoções")
        return False
    
    try:
        with conn.cursor() as cursor:
            ids_promocoes = []
            
            for promocao in promocoes:
                sql_cabecalho = """
                    INSERT INTO prc_promocoes 
                    (Descricao, DataInicio, DataFim, Lojas, finalidade_padrao)
                    VALUES (%s, %s, %s, %s, %s)
                """
                
                cursor.execute(sql_cabecalho, (
                    promocao['descricao'],
                    promocao['data_inicio'],
                    promocao['data_fim'],
                    promocao['lojas'],
                    promocao['finalidade']
                ))
                
                id_promocao = cursor.lastrowid
                ids_promocoes.append(id_promocao)
                
                produtos_inseridos = 0
                for produto in promocao['produtos']:
                    sql_item = """
                        INSERT INTO prc_promocaoitens 
                        (CodPromocao, CODIGOINT, QtdEstimada, VlrVenda, Local, finalidade)
                        VALUES (%s, %s, %s, %s, %s, %s)
                    """
                    
                    cursor.execute(sql_item, (
                        id_promocao,
                        produto['Código'],
                        int(produto['Quantidade']),
                        float(produto['PRECO_SUGERIDO']),
                        'O',
                        promocao['finalidade']
                    ))
                    produtos_inseridos += 1
                
                st.success(f"✅ Promoção criada:{id_promocao}")
                st.write("---")
                
        conn.commit()
        return True
        
    except Exception as e:
        st.error(f"Erro ao criar promoções: {e}")
        conn.rollback()
        return False
    finally:
        if conn:
            conn.close()

if "loja_selecionada" not in st.session_state:
    st.session_state.loja_selecionada = None
if "dados_editados" not in st.session_state:
    st.session_state.dados_editados = None
if "dias_ordenados" not in st.session_state:
    st.session_state.dias_ordenados = []
if "precos_alterados" not in st.session_state:
    st.session_state.precos_alterados = {}

st.title("Painel de Visualização de Solicitações")
    
st.subheader("Selecione a Loja")
cols = st.columns(5)
for i in range(1, 31):
    loja_label = f"{i:03d}" 
    if cols[(i-1) % 5].button(loja_label, key=f"loja_{loja_label}"):
        st.session_state.loja_selecionada = loja_label
        st.session_state.dados_editados = None
        st.session_state.dias_ordenados = []
        st.session_state.precos_alterados = {}

if st.session_state.loja_selecionada:
    loja_clicada = st.session_state.loja_selecionada
    st.header(f"Solicitações para a Loja: {loja_clicada}")
    
    hoje = datetime.now().date()
    ontem = hoje - timedelta(days=1)
    oito_dias_atras = hoje - timedelta(days=7)
    
    nome_ontem = get_nome_dia_portugues(ontem)
    data_ontem = formatar_data_brasileira(ontem)
    
    if st.session_state.dados_editados is None:
        df_solicitacoes, dias_ordenados = buscar_solicitacoes(loja_clicada)
        if not df_solicitacoes.empty:
            df_solicitacoes['Excluir'] = False
            st.session_state.dados_editados = df_solicitacoes
            st.session_state.dias_ordenados = dias_ordenados
        else:
            st.session_state.dados_editados = pd.DataFrame()
            st.session_state.dias_ordenados = []

    if st.session_state.dados_editados.empty:
        st.info("Nenhuma solicitação encontrada para esta loja no período selecionado.")
    else:
        df_para_editar = st.session_state.dados_editados.copy()
        
        for idx, novo_preco in st.session_state.precos_alterados.items():
            if idx < len(df_para_editar):
                df_para_editar.at[idx, 'PRECO_SUGERIDO'] = novo_preco
        
        colunas_vendas = [f"Vendas_{dia}" for dia in st.session_state.dias_ordenados]
        coluna_order = [
            "Código", 
            "Descrição", 
            "Quantidade",
            "Validade", 
            "PRECO_SUGERIDO",
            "Margem",
            *colunas_vendas,
            "Excluir"
        ]
        
        column_config = {
            "Excluir": st.column_config.CheckboxColumn("Excluir", default=False),
            "Validade": st.column_config.DateColumn("Validade", format="DD/MM/YYYY", disabled=True),
            "Quantidade": st.column_config.NumberColumn("Quantidade", min_value=0, step=1, format="%d"),
            "PRECO_SUGERIDO": st.column_config.NumberColumn(
                "Preço Venda (Sug.)",
                min_value=0.00, step=0.01,
                format="R$ %.2f"
            ),
            "Margem": st.column_config.NumberColumn("Margem %", format="%.2f%%", disabled=True),
            "Código": st.column_config.TextColumn(disabled=True),
            "Descrição": st.column_config.TextColumn(disabled=True),
        }
        
        for dia in st.session_state.dias_ordenados:
            column_config[f"Vendas_{dia}"] = st.column_config.TextColumn(dia, disabled=True)
        
        edited_df = st.data_editor(
            df_para_editar,
            key=f"editor_{loja_clicada}",
            column_order=coluna_order,
            column_config=column_config,
            hide_index=True, 
            use_container_width=True
        )

        st.markdown("---")
        col1, col2, col3 = st.columns([1, 2, 1])
        
        with col2:
            if st.button("🚀 ENVIAR PROMOÇÕES", type="primary", use_container_width=True):
                with st.spinner("Criando promoções..."):
                    produtos_para_enviar = edited_df[~edited_df['Excluir']]
                    
                    if not produtos_para_enviar.empty:
                        promocoes = criar_promocoes(loja_clicada, produtos_para_enviar)
                        
                        if promocoes:
                            sucesso = enviar_para_banco(promocoes)
                        else:
                            st.warning("Nenhuma promoção foi criada. Verifique os produtos.")
                    else:
                        st.warning("Nenhum produto selecionado para enviar.")

        if not edited_df.equals(df_para_editar):
            for idx, (old_row, new_row) in enumerate(zip(df_para_editar.to_dict('records'), edited_df.to_dict('records'))):
                if old_row['PRECO_SUGERIDO'] != new_row['PRECO_SUGERIDO']:
                    nova_margem = buscar_margem_sql(new_row['Código'], new_row['PRECO_SUGERIDO'])
                    edited_df.at[idx, 'Margem'] = nova_margem
                    st.session_state.precos_alterados[idx] = new_row['PRECO_SUGERIDO']
            
            st.session_state.dados_editados = edited_df
            st.rerun()

else:
    st.info("Clique em um botão de loja acima para ver as solicitações.")