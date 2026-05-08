import streamlit as st
import pandas as pd
import plotly.express as px
import plotly.graph_objects as go
from plotly.subplots import make_subplots
import anthropic
import os
from datetime import datetime, timedelta
import warnings
warnings.filterwarnings("ignore")

st.set_page_config(
    page_title="VAMBE Analytics",
    page_icon="📊",
    layout="wide",
    initial_sidebar_state="expanded",
)

ETAPA_ORDER = [
    "Inicial", "Start", "Asistencia Humana", "Agendamiento",
    "Visita Agendada", "Interesado - calificación", "Vende tu campo", "Perdidos"
]

FUNNEL_STAGES = [
    "Inicial", "Start", "Asistencia Humana", "Agendamiento",
    "Visita Agendada", "Interesado - calificación", "Cliente escrituró"
]


@st.cache_data
def load_data(file) -> pd.DataFrame:
    if file.name.endswith(".xlsx") or file.name.endswith(".xls"):
        df = pd.read_excel(file)
    else:
        df = pd.read_csv(file)

    if "Fecha Creación" in df.columns:
        df["Fecha Creación"] = pd.to_datetime(df["Fecha Creación"], errors="coerce")
    if "Fecha" in df.columns:
        df["Fecha"] = pd.to_datetime(df["Fecha"], errors="coerce")

    date_col = "Fecha Creación" if "Fecha Creación" in df.columns else "Fecha"
    if date_col in df.columns:
        df["Semana"] = df[date_col].dt.to_period("W").apply(lambda p: p.start_time if pd.notna(p) else pd.NaT)
        df["Día"] = df[date_col].dt.date

    return df


def metric_card(col, label, value, delta=None, delta_color="normal"):
    col.metric(label=label, value=value, delta=delta, delta_color=delta_color)


def kpi_section(df: pd.DataFrame):
    total = len(df)
    won = (df["Estado Resolución"] == "won").sum() if "Estado Resolución" in df.columns else 0
    lost = (df["Estado Resolución"] == "lost").sum() if "Estado Resolución" in df.columns else 0
    active = (df["Estado Ciclo"] == "open").sum() if "Estado Ciclo" in df.columns else 0
    conv_rate = f"{won/total*100:.1f}%" if total > 0 else "0%"
    ai_att = (df["Estado Atención"] == "ai-attended").sum() if "Estado Atención" in df.columns else 0
    ai_rate = f"{ai_att/total*100:.1f}%" if total > 0 else "0%"

    c1, c2, c3, c4, c5 = st.columns(5)
    metric_card(c1, "Total Leads", f"{total:,}")
    metric_card(c2, "Activos", f"{active:,}")
    metric_card(c3, "Convertidos (won)", f"{won:,}")
    metric_card(c4, "Tasa Conversión", conv_rate)
    metric_card(c5, "Atendidos por IA", ai_rate)


def funnel_chart(df: pd.DataFrame):
    if "Etapa" not in df.columns:
        return

    counts = df["Etapa"].value_counts()
    stages = [s for s in FUNNEL_STAGES if s in counts.index]
    values = [counts[s] for s in stages]

    if not stages:
        return

    fig = go.Figure(go.Funnel(
        y=stages,
        x=values,
        textposition="inside",
        textinfo="value+percent initial",
        marker=dict(color=px.colors.sequential.Blues_r[:len(stages)]),
    ))
    fig.update_layout(
        title="Embudo de Conversión",
        height=400,
        margin=dict(l=10, r=10, t=40, b=10),
    )
    st.plotly_chart(fig, use_container_width=True)


def leads_over_time(df: pd.DataFrame):
    date_col = "Fecha Creación" if "Fecha Creación" in df.columns else None
    if date_col is None:
        return

    granularity = st.radio("Granularidad", ["Diario", "Semanal"], horizontal=True, key="gran_time")

    if granularity == "Diario":
        ts = df.groupby("Día").size().reset_index(name="Leads")
        ts["Día"] = pd.to_datetime(ts["Día"])
        fig = px.bar(ts, x="Día", y="Leads", title="Leads por Día", color_discrete_sequence=["#1f77b4"])
    else:
        ts = df.groupby("Semana").size().reset_index(name="Leads")
        ts["Semana"] = pd.to_datetime(ts["Semana"])
        fig = px.bar(ts, x="Semana", y="Leads", title="Leads por Semana", color_discrete_sequence=["#1f77b4"])

    fig.update_layout(height=350, margin=dict(l=10, r=10, t=40, b=10))
    st.plotly_chart(fig, use_container_width=True)


def campaign_section(df: pd.DataFrame):
    if "Ad Content" not in df.columns:
        return

    camp_df = df[df["Ad Content"].notna()].copy()
    if camp_df.empty:
        st.info("No hay datos de campaña disponibles.")
        return

    total_by_camp = camp_df.groupby("Ad Content").size().reset_index(name="Leads")
    won_by_camp = camp_df[camp_df["Estado Resolución"] == "won"].groupby("Ad Content").size().reset_index(name="Convertidos")
    camp_stats = total_by_camp.merge(won_by_camp, on="Ad Content", how="left").fillna(0)
    camp_stats["Tasa Conv %"] = (camp_stats["Convertidos"] / camp_stats["Leads"] * 100).round(1)
    camp_stats = camp_stats.sort_values("Leads", ascending=False)

    col1, col2 = st.columns(2)
    with col1:
        fig = px.bar(
            camp_stats.head(10), x="Leads", y="Ad Content",
            orientation="h", title="Leads por Campaña",
            color="Leads", color_continuous_scale="Blues",
        )
        fig.update_layout(height=380, margin=dict(l=10, r=10, t=40, b=10), showlegend=False)
        st.plotly_chart(fig, use_container_width=True)

    with col2:
        fig = px.bar(
            camp_stats.head(10), x="Tasa Conv %", y="Ad Content",
            orientation="h", title="Tasa de Conversión por Campaña (%)",
            color="Tasa Conv %", color_continuous_scale="Greens",
        )
        fig.update_layout(height=380, margin=dict(l=10, r=10, t=40, b=10), showlegend=False)
        st.plotly_chart(fig, use_container_width=True)

    st.dataframe(
        camp_stats.rename(columns={"Ad Content": "Campaña"}),
        use_container_width=True,
        hide_index=True,
    )


def attention_section(df: pd.DataFrame):
    if "Estado Atención" not in df.columns:
        return

    att_counts = df["Estado Atención"].value_counts().reset_index()
    att_counts.columns = ["Tipo", "Cantidad"]

    label_map = {
        "attended": "Humano",
        "ai-attended": "IA (VAMBE)",
        "unattended": "Sin atender",
    }
    att_counts["Tipo"] = att_counts["Tipo"].map(label_map).fillna(att_counts["Tipo"])

    fig = px.pie(
        att_counts, names="Tipo", values="Cantidad",
        title="Tipo de Atención",
        color_discrete_sequence=px.colors.qualitative.Set2,
        hole=0.4,
    )
    fig.update_layout(height=320, margin=dict(l=10, r=10, t=40, b=10))
    st.plotly_chart(fig, use_container_width=True)


def lead_score_section(df: pd.DataFrame):
    if "Lead Score" not in df.columns:
        return

    scored = df[df["Lead Score"] > 0]
    if scored.empty:
        st.info("Sin leads con score > 0 en el período seleccionado.")
        return

    fig = px.histogram(
        scored, x="Lead Score", nbins=20,
        title="Distribución de Lead Score (solo leads con score > 0)",
        color_discrete_sequence=["#ff7f0e"],
    )
    fig.update_layout(height=300, margin=dict(l=10, r=10, t=40, b=10))
    st.plotly_chart(fig, use_container_width=True)


def ai_analysis(df: pd.DataFrame, api_key: str):
    st.markdown("### Análisis con IA")
    user_question = st.text_area(
        "Hazme una pregunta sobre los datos:",
        placeholder="Ej: ¿Cuáles son las campañas con mejor ROI? ¿Por qué se pierden tantos leads en Asistencia Humana?",
        height=80,
    )

    if st.button("Analizar", type="primary") and user_question:
        summary = build_data_summary(df)
        with st.spinner("Analizando..."):
            try:
                client = anthropic.Anthropic(api_key=api_key)
                message = client.messages.create(
                    model="claude-sonnet-4-6",
                    max_tokens=1024,
                    system=(
                        "Eres un analista de datos experto en marketing digital y ventas inmobiliarias. "
                        "Analizas datos de leads de campañas en Meta (Facebook/Instagram) atendidos por VAMBE, "
                        "un agente de IA de WhatsApp. Responde en español, de forma clara y con recomendaciones accionables."
                    ),
                    messages=[
                        {
                            "role": "user",
                            "content": f"Resumen de los datos actuales:\n{summary}\n\nPregunta: {user_question}",
                        }
                    ],
                )
                st.markdown(message.content[0].text)
            except anthropic.AuthenticationError:
                st.error("API Key inválida. Revisa la clave en la barra lateral.")
            except Exception as e:
                st.error(f"Error: {e}")


def build_data_summary(df: pd.DataFrame) -> str:
    total = len(df)
    won = (df["Estado Resolución"] == "won").sum() if "Estado Resolución" in df.columns else 0
    lost = (df["Estado Resolución"] == "lost").sum() if "Estado Resolución" in df.columns else 0
    active = (df["Estado Ciclo"] == "open").sum() if "Estado Ciclo" in df.columns else 0

    etapas = df["Etapa"].value_counts().to_dict() if "Etapa" in df.columns else {}
    campanas = df["Ad Content"].value_counts().head(8).to_dict() if "Ad Content" in df.columns else {}
    atencion = df["Estado Atención"].value_counts().to_dict() if "Estado Atención" in df.columns else {}

    date_col = "Fecha Creación" if "Fecha Creación" in df.columns else None
    date_range = ""
    if date_col:
        min_d = df[date_col].min()
        max_d = df[date_col].max()
        date_range = f"Período: {min_d.strftime('%d/%m/%Y')} - {max_d.strftime('%d/%m/%Y')}"

    return f"""
Total leads: {total:,}
{date_range}
Leads activos: {active:,}
Convertidos (won): {won}
Perdidos (lost): {lost}
Tasa conversión: {won/total*100:.2f}%

Distribución por etapa: {etapas}
Top campañas por leads: {campanas}
Tipo de atención: {atencion}
""".strip()


# ── SIDEBAR ──────────────────────────────────────────────────────────────────

st.sidebar.image("https://img.shields.io/badge/VAMBE-Analytics-blue?style=for-the-badge", width=200)
st.sidebar.title("VAMBE Analytics")

api_key = st.sidebar.text_input("API Key de Anthropic (opcional)", type="password", help="Para habilitar análisis con IA")

uploaded = st.sidebar.file_uploader("Cargar datos (CSV o Excel)", type=["csv", "xlsx", "xls"])

# ── MAIN ──────────────────────────────────────────────────────────────────────

st.title("📊 VAMBE – Dashboard de Leads")

if uploaded is None:
    st.info("Sube un archivo CSV o Excel desde la barra lateral para comenzar.")
    st.markdown("""
**Columnas esperadas:**
| Columna | Descripción |
|---|---|
| `Fecha Creación` | Fecha y hora del lead |
| `Etapa` | Etapa actual en el embudo |
| `Estado Ciclo` | `open` / `closed` |
| `Estado Resolución` | `pending` / `won` / `lost` |
| `Ad Content` | Nombre de la campaña Meta |
| `Estado Atención` | `attended` / `ai-attended` / `unattended` |
| `Lead Score` | Puntuación del lead (0–100) |
""")
    st.stop()

df_raw = load_data(uploaded)

# ── FILTROS ──────────────────────────────────────────────────────────────────

st.sidebar.markdown("---")
st.sidebar.subheader("Filtros")

date_col = "Fecha Creación" if "Fecha Creación" in df_raw.columns else None
df = df_raw.copy()

if date_col and df[date_col].notna().any():
    min_date = df[date_col].min().date()
    max_date = df[date_col].max().date()
    date_range = st.sidebar.date_input(
        "Rango de fechas",
        value=(min_date, max_date),
        min_value=min_date,
        max_value=max_date,
    )
    if isinstance(date_range, (list, tuple)) and len(date_range) == 2:
        start, end = date_range
        df = df[(df[date_col].dt.date >= start) & (df[date_col].dt.date <= end)]

if "Ad Content" in df.columns:
    campaigns = sorted(df["Ad Content"].dropna().unique().tolist())
    selected_camps = st.sidebar.multiselect("Campañas", campaigns, default=campaigns)
    if selected_camps:
        df = df[df["Ad Content"].isin(selected_camps)]

if "Estado Resolución" in df.columns:
    resolutions = sorted(df["Estado Resolución"].dropna().unique().tolist())
    selected_res = st.sidebar.multiselect("Estado Resolución", resolutions, default=resolutions)
    if selected_res:
        df = df[df["Estado Resolución"].isin(selected_res)]

st.sidebar.markdown(f"**{len(df):,}** leads en vista actual")

# ── TABS ─────────────────────────────────────────────────────────────────────

tab_overview, tab_funnel, tab_campaigns, tab_attention, tab_score, tab_ai = st.tabs([
    "📈 Resumen", "🔽 Embudo", "📣 Campañas", "🤖 Atención", "⭐ Lead Score", "💬 IA"
])

with tab_overview:
    kpi_section(df)
    st.markdown("---")
    leads_over_time(df)

with tab_funnel:
    funnel_chart(df)
    if "Etapa" in df.columns:
        st.markdown("**Distribución por Etapa**")
        etapa_df = df["Etapa"].value_counts().reset_index()
        etapa_df.columns = ["Etapa", "Leads"]
        st.dataframe(etapa_df, use_container_width=True, hide_index=True)

with tab_campaigns:
    campaign_section(df)

with tab_attention:
    col1, col2 = st.columns([1, 1])
    with col1:
        attention_section(df)
    with col2:
        if "Estado Atención" in df.columns and date_col:
            att_time = df.groupby(["Semana", "Estado Atención"]).size().reset_index(name="Leads")
            att_time["Semana"] = pd.to_datetime(att_time["Semana"])
            label_map = {"attended": "Humano", "ai-attended": "IA (VAMBE)", "unattended": "Sin atender"}
            att_time["Estado Atención"] = att_time["Estado Atención"].map(label_map).fillna(att_time["Estado Atención"])
            fig = px.bar(
                att_time, x="Semana", y="Leads", color="Estado Atención",
                title="Tipo de Atención por Semana", barmode="stack",
                color_discrete_map={"Humano": "#2196F3", "IA (VAMBE)": "#4CAF50", "Sin atender": "#FF5722"},
            )
            fig.update_layout(height=320, margin=dict(l=10, r=10, t=40, b=10))
            st.plotly_chart(fig, use_container_width=True)

with tab_score:
    lead_score_section(df)
    if "Lead Score" in df.columns and "Ad Content" in df.columns:
        score_by_camp = df[df["Lead Score"] > 0].groupby("Ad Content")["Lead Score"].mean().reset_index()
        score_by_camp.columns = ["Campaña", "Score Promedio"]
        score_by_camp = score_by_camp.sort_values("Score Promedio", ascending=False)
        fig = px.bar(
            score_by_camp, x="Score Promedio", y="Campaña",
            orientation="h", title="Lead Score Promedio por Campaña",
            color="Score Promedio", color_continuous_scale="YlOrRd",
        )
        fig.update_layout(height=350, margin=dict(l=10, r=10, t=40, b=10))
        st.plotly_chart(fig, use_container_width=True)

with tab_ai:
    if not api_key:
        st.warning("Ingresa tu API Key de Anthropic en la barra lateral para usar el análisis con IA.")
    else:
        ai_analysis(df, api_key)
