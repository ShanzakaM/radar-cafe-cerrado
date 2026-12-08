import calendar
import requests
import pandas as pd
import plotly.express as px
import streamlit as st
import yfinance as yf

st.set_page_config(
    page_title="Radar Cerrado Mineiro | Café Arábica",
    page_icon="☕",
    layout="wide",
)

# --- DADOS OFICIAIS IBGE/PAM (2021-2025) - CERRADO MINEIRO ---
ANOS = [2021, 2022, 2023, 2024, 2025]
DADOS_IBGE = {
    "Araxá": {"lat": -19.59, "lon": -46.94, "area": [3402, 3403, 3703, 3403, 2940], "rend_kg": [1250, 1078, 1638, 1412, 1537], "valor_mil": [61297, 75459, 84219, 96777, 150141]},
    "Patrocínio": {"lat": -18.94, "lon": -46.99, "area": [42092, 36931, 43130, 42830, 43850], "rend_kg": [1437, 944, 2437, 1500, 1110], "valor_mil": [814803, 717371, 1461054, 1387740, 1601697]},
    "Monte Carmelo": {"lat": -18.72, "lon": -47.49, "area": [15750, 16170, 17550, 16200, 16630], "rend_kg": [1800, 1746, 2490, 1560, 1680], "valor_mil": [378236, 580568, 612456, 531167, 922513]},
    "Carmo do Paranaíba": {"lat": -19.00, "lon": -46.31, "area": [10760, 10810, 11709, 11540, 10690], "rend_kg": [1541, 1393, 2370, 2103, 1562], "valor_mil": [218704, 321232, 387463, 485420, 542620]},
    "Campos Altos": {"lat": -19.69, "lon": -46.17, "area": [8330, 9470, 9870, 10070, 9620], "rend_kg": [1200, 1680, 1380, 1500, 1020], "valor_mil": [131198, 326951, 190512, 312642, 322635]},
    "São Gotardo": {"lat": -19.31, "lon": -46.05, "area": [1825, 1925, 2018, 2025, 2015], "rend_kg": [1260, 1500, 1500, 1668, 1210], "valor_mil": [31108, 61610, 41861, 68072, 79357]},
}

# --- FUNCOES DE INGESTAO VIA APIS ABERTAS ---
@st.cache_data(ttl=86400)
def buscar_clima_nasa(lat: float, lon: float) -> pd.DataFrame:
    """NASA POWER: chuva, temp max e umidade do solo na raiz (GWETROOT)."""
    url = (
        "https://power.larc.nasa.gov/api/temporal/monthly/point"
        f"?parameters=PRECTOTCORR,T2M_MAX,GWETROOT&community=AG&longitude={lon}&latitude={lat}"
        "&start=2021&end=2025&format=JSON"
    )
    resp = requests.get(url, timeout=15)
    resp.raise_for_status()
    params = resp.json()["properties"]["parameter"]
    prec = params["PRECTOTCORR"]
    tmax = params["T2M_MAX"]
    solo = params["GWETROOT"]

    linhas = []
    for ano in ANOS:
        chuva_anual = 0.0
        florada_mm = 0.0
        florada_tmax = 0.0
        umidade_florada = []
        for mes in range(1, 13):
            chave = f"{ano}{mes:02d}"
            dias = calendar.monthrange(ano, mes)[1]
            mm_mes = max(0.0, prec.get(chave, 0.0)) * dias
            chuva_anual += mm_mes
            if mes in (9, 10, 11):
                florada_mm += mm_mes
                florada_tmax = max(florada_tmax, tmax.get(chave, 0.0))
                u = solo.get(chave, -999)
                if u >= 0:
                    umidade_florada.append(u * 100)  # converte para %
        linhas.append({
            "Ano": ano,
            "Chuva Anual (mm)": round(chuva_anual, 1),
            "Florada Set-Nov (mm)": round(florada_mm, 1),
            "Temp. Máx. Florada (°C)": round(florada_tmax, 2),
            "Umidade Solo Raiz (%)": round(sum(umidade_florada) / len(umidade_florada), 1) if umidade_florada else None,
        })
    return pd.DataFrame(linhas)


@st.cache_data(ttl=10800)
def buscar_previsao_open_meteo(lat: float, lon: float) -> pd.DataFrame:
    """Open-Meteo: previsao gratuita 14 dias (chuva, temp max, evapotranspiracao)."""
    url = (
        "https://api.open-meteo.com/v1/forecast"
        f"?latitude={lat}&longitude={lon}"
        "&daily=precipitation_sum,temperature_2m_max,et0_fao_evapotranspiration"
        "&forecast_days=14&timezone=America/Sao_Paulo"
    )
    resp = requests.get(url, timeout=10)
    resp.raise_for_status()
    d = resp.json()["daily"]
    return pd.DataFrame({
        "Data": d["time"],
        "Chuva (mm)": d["precipitation_sum"],
        "Temp. Máx. (°C)": d["temperature_2m_max"],
        "Evapotranspiração (mm)": d["et0_fao_evapotranspiration"],
    })


@st.cache_data(ttl=14400)
def buscar_bcb_serie(codigo: int):
    """Banco Central (SGS): 1 = Dolar PTAX, 432 = Meta Selic (% a.a.)."""
    url = f"https://api.bcb.gov.br/dados/serie/bcdata.sgs.{codigo}/dados/ultimos/1?formato=json"
    resp = requests.get(url, timeout=10)
    resp.raise_for_status()
    item = resp.json()[0]
    return float(item["valor"]), item["data"]


@st.cache_data(ttl=3600)
def buscar_cafe_ny():
    """Yahoo Finance: Contrato futuro Cafe Arabica NY (KC=F, centavos de dolar/libra)."""
    hist = yf.Ticker("KC=F").history(period="5d")
    if hist.empty:
        return None, None
    ultimo = float(hist["Close"].iloc[-1])
    anterior = float(hist["Close"].iloc[-2]) if len(hist) > 1 else ultimo
    var_pct = ((ultimo / anterior) - 1) * 100
    return ultimo, var_pct


# --- BARRA LATERAL ---
st.sidebar.title("Configurações do Radar")
cidade = st.sidebar.selectbox("Selecione o Polo Cafeeiro:", list(DADOS_IBGE.keys()))
preco_stress = st.sidebar.slider("Simular Preço da Saca (R$):", 1000, 2800, 1200, 50)
st.sidebar.caption("APIs ao vivo: NASA POWER | Open-Meteo | Banco Central | Bolsa NY (ICE) | IBGE/PAM.")

info = DADOS_IBGE[cidade]
df_econ = pd.DataFrame({
    "Ano": ANOS,
    "Área Colhida (ha)": info["area"],
    "Sacas/ha": [round(r / 60.0, 2) for r in info["rend_kg"]],
    "Valor Produção (R$ mi)": [round(v / 1000.0, 2) for v in info["valor_mil"]],
})
df_econ["Produção (sacas)"] = (df_econ["Área Colhida (ha)"] * df_econ["Sacas/ha"]).round(0)
df_econ["Preço Implícito (R$/saca)"] = ((df_econ["Valor Produção (R$ mi)"] * 1_000_000) / df_econ["Produção (sacas)"]).round(2)

# --- CARREGAMENTO DAS APIS ---
try:
    df_clima = buscar_clima_nasa(info["lat"], info["lon"])
    media_florada = df_clima["Florada Set-Nov (mm)"].mean()
    florada_2025 = df_clima.loc[df_clima["Ano"] == 2025, "Florada Set-Nov (mm)"].values[0]
    tmax_2025 = df_clima.loc[df_clima["Ano"] == 2025, "Temp. Máx. Florada (°C)"].values[0]
    solo_2025 = df_clima.loc[df_clima["Ano"] == 2025, "Umidade Solo Raiz (%)"].values[0]
    desvio_florada = ((florada_2025 / media_florada) - 1) * 100
    score_risco = int(round(max(0, min(60, -desvio_florada * 1.2)) + max(0, min(40, (tmax_2025 - 34.0) * 8))))
    nasa_ok = True
except Exception:
    nasa_ok, score_risco = False, None

try:
    df_prev = buscar_previsao_open_meteo(info["lat"], info["lon"])
    chuva_14d = df_prev["Chuva (mm)"].sum()
    et0_14d = df_prev["Evapotranspiração (mm)"].sum()
    balanco_14d = chuva_14d - et0_14d
    prev_ok = True
except Exception:
    prev_ok = False

try:
    dolar, data_dolar = buscar_bcb_serie(1)
    selic, _ = buscar_bcb_serie(432)
    bcb_ok = True
except Exception:
    dolar, selic, bcb_ok = None, None, False

try:
    ny_cents, ny_var = buscar_cafe_ny()
    ny_ok = ny_cents is not None
except Exception:
    ny_cents, ny_var, ny_ok = None, None, False

saca_ny_brl = ((ny_cents / 100.0) * 132.277 * dolar) if (ny_ok and bcb_ok) else None

# --- CABECALHO ---
st.title(f"Radar Geoespacial & Macro — {cidade} (MG)")
st.markdown("Inteligência em tempo quase real conectando **Satélite, Previsão Climática, Macroeconomia e Produtividade Oficial**.")

# --- BLOCO 1: VEREDITO DO DIA (INSIGHTS PRONTOS) ---
st.subheader("Veredito do Dia (Leitura Executiva Automática)")
v1, v2, v3 = st.columns(3)

with v1:
    if nasa_ok and prev_ok:
        nivel = "ALTO" if score_risco >= 60 else ("MODERADO" if score_risco >= 35 else "BAIXO")
        st.info(
            f"**1. Semáforo Climático ({nivel} — {score_risco}/100)**\n\n"
            f"Florada 2025 fechou em **{florada_2025:.0f} mm** ({desvio_florada:+.1f}% vs média) "
            f"com umidade de raiz em **{solo_2025:.0f}%**. Nos próximos 14 dias, o balanço hídrico previsto "
            f"(chuva minus perda) é de **{balanco_14d:+.1f} mm**."
        )
    else:
        st.info("**1. Semáforo Climático:** Aguardando resposta das APIs de clima.")

with v2:
    if saca_ny_brl and bcb_ok:
        st.success(
            f"**2. Termômetro Macro & Preço**\n\n"
            f"Paridade NY convertida hoje: **R$ {saca_ny_brl:,.0f}/saca** (NY: {ny_cents:.1f} c/lb, {ny_var:+.1f}%). "
            f"Dólar PTAX a **R$ {dolar:.2f}** e Selic a **{selic:.2f}% a.a.**, mantendo o custo de custeio elevado."
        )
    else:
        st.success("**2. Termômetro Macro:** Consulte a aba Macro para simulação de cenários.")

with v3:
    row25 = df_econ[df_econ["Ano"] == 2025].iloc[0]
    media_sc = df_econ["Sacas/ha"].mean()
    diff_sc = ((row25["Sacas/ha"] / media_sc) - 1) * 100
    st.warning(
        f"**3. Exposição Municipal ({cidade})**\n\n"
        f"Movimenta **R$ {row25['Valor Produção (R$ mi)']:.1f} mi** em **{int(row25['Área Colhida (ha)']):,} ha**. "
        f"Produtividade de 2025 (**{row25['Sacas/ha']:.1f} sc/ha**) ficou **{diff_sc:+.1f}%** frente à média de 5 anos."
    )

st.divider()

# --- ABAS DO DASHBOARD ---
aba1, aba2, aba3, aba4 = st.tabs([
    "1. Clima & Solo (NASA)",
    "2. Previsão 14 Dias (Open-Meteo)",
    "3. Macro, Preço & Stress Test",
    "4. Benchmark Cerrado Mineiro",
])

with aba1:
    if nasa_ok:
        c1, c2 = st.columns(2)
        c1.plotly_chart(px.bar(df_clima, x="Ano", y="Florada Set-Nov (mm)", title=f"Chuva na Florada (Set–Nov) — {cidade}", text_auto=True, color_discrete_sequence=["#1f6f54"]), use_container_width=True)
        c2.plotly_chart(px.line(df_clima, x="Ano", y="Umidade Solo Raiz (%)", markers=True, title=f"Umidade do Solo na Raiz (GWETROOT %) — {cidade}", color_discrete_sequence=["#2980b9"]), use_container_width=True)
        st.dataframe(df_clima, use_container_width=True, hide_index=True)
    else:
        st.warning("API da NASA POWER temporariamente indisponível.")

with aba2:
    if prev_ok:
        p1, p2, p3 = st.columns(3)
        p1.metric("Chuva Prevista (14 dias)", f"{chuva_14d:.1f} mm")
        p2.metric("Evapotranspiração (14 dias)", f"{et0_14d:.1f} mm")
        p3.metric("Balanço Hídrico (14 dias)", f"{balanco_14d:+.1f} mm")
        st.plotly_chart(px.bar(df_prev, x="Data", y=["Chuva (mm)", "Evapotranspiração (mm)"], barmode="group", title=f"Chuva vs. Perda Hídrica (Próximos 14 dias) — {cidade}"), use_container_width=True)
    else:
        st.warning("API Open-Meteo temporariamente indisponível.")

with aba3:
    m1, m2, m3 = st.columns(3)
    m1.metric("Café NY Convertido (Paridade)", f"R$ {saca_ny_brl:,.0f}/sc".replace(",", ".") if saca_ny_brl else "—")
    m2.metric("Dólar PTAX (BCB)", f"R$ {dolar:.2f}" if bcb_ok else "—")
    m3.metric("Taxa Selic (BCB)", f"{selic:.2f}% a.a." if bcb_ok else "—")

    st.subheader(f"Simulador de Stress de Preço — {cidade} (Volume 2025)")
    receita_real = row25["Valor Produção (R$ mi)"]
    receita_sim = (row25["Produção (sacas)"] * preco_stress) / 1_000_000
    diff_mi = receita_sim - receita_real
    diff_pct = ((receita_sim / receita_real) - 1) * 100

    s1, s2, s3 = st.columns(3)
    s1.metric("Receita Real 2025", f"R$ {receita_real:.2f} mi")
    s2.metric(f"Receita a R$ {preco_stress}/saca", f"R$ {receita_sim:.2f} mi", f"{diff_pct:+.1f}%")
    s3.metric("Impacto Financeiro", f"R$ {diff_mi:+.2f} mi")

with aba4:
    linhas_bench = []
    for nome, d in DADOS_IBGE.items():
        linhas_bench.append({
            "Município": nome,
            "Área 2025 (ha)": d["area"][4],
            "Sacas/ha (2025)": round(d["rend_kg"][4] / 60.0, 2),
            "Valor 2025 (R$ mi)": round(d["valor_mil"][4] / 1000.0, 2),
        })
    df_bench = pd.DataFrame(linhas_bench).sort_values("Valor 2025 (R$ mi)", ascending=False)
    st.plotly_chart(px.bar(df_bench, x="Município", y="Sacas/ha (2025)", title="Produtividade Comparada — Cerrado Mineiro (2025)", text_auto=True, color="Valor 2025 (R$ mi)", color_continuous_scale="YlGn"), use_container_width=True)
    st.dataframe(df_bench, use_container_width=True, hide_index=True)
