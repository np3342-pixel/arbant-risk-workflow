# arbant_dashboard_vFinal.py
# ARBANT Early Attention Workflow (Final) with SQLite audit trail + safe schema migration (Option A)
# Changes applied:
# 1) Removed "Key Change" section from Details
# 2) Fixed Plotly color hex to 6-digit (#4CAF50)

import os
import sqlite3
import time
from datetime import datetime, date

import pandas as pd
import plotly.graph_objects as go
import streamlit as st

# =============================================================================
# CONFIGURATION
# =============================================================================
st.set_page_config(
    page_title="ARBANT | Early Attention Workflow",
    page_icon="🛡️",
    layout="wide",
)

DATA_FILE = "GATE2_Results_v1.3_Expert.xlsx"
DB_FILE = "arbant_actions.db"

# Recovery rate assumption (configurable)
RECOVERY_RATE_ASSUMPTION = 0.75  # Update when you have historical evidence

# Exposure mapping (exposure_band -> Crores)
EXPOSURE_MAP = {
    "<1L": 0.005,
    "1-5L": 0.03,
    "5-10L": 0.075,
    "10-25L": 0.175,
    ">25L": 0.40,
    "Unknown": 0.10,
}

# =============================================================================
# UI STYLING
# =============================================================================
st.markdown(
    """
<style>
@import url('https://fonts.googleapis.com/css2?family=Rajdhani:wght@600;700&family=Inter:wght@400;500;600;700&display=swap');

.stApp { background: linear-gradient(135deg, #F5F7FA 0%, #E8EDF3 100%); }

h1 {
  font-family: 'Rajdhani', sans-serif !important;
  font-weight: 700 !important;
  color: #0A1929 !important;
  font-size: 48px !important;
  letter-spacing: 2px !important;
  text-shadow: 2px 2px 4px rgba(10, 25, 41, 0.2);
}

h1::before { content: "🛡️ "; font-size: 48px; margin-right: 10px; }

.stApp > header + div h3 { color: #2E4A6B !important; font-weight: 600 !important; font-size: 20px !important; }

[data-testid="stMetricValue"] {
  font-size: 36px !important;
  font-weight: 700 !important;
  font-family: 'Rajdhani', sans-serif !important;
  color: #0A1929 !important;
}

div[data-testid="stMetric"] {
  background: linear-gradient(135deg, #FFFFFF 0%, #F9FAFB 100%);
  padding: 20px;
  border-radius: 16px;
  border: 2px solid #E2E8F0;
  box-shadow: 0 4px 6px rgba(0,0,0,0.07), 0 10px 20px rgba(0,0,0,0.05);
  transition: all 0.3s ease;
}

div[data-testid="stMetric"]:hover {
  transform: translateY(-4px);
  box-shadow: 0 8px 12px rgba(0,0,0,0.12), 0 16px 32px rgba(0,0,0,0.08);
  border-color: #4A7BA7;
}

[data-testid="stVerticalBlock"] > div[data-testid="stVerticalBlock"] {
  background: white;
  border-radius: 16px;
  border: 2px solid #E2E8F0;
  box-shadow: 0 4px 12px rgba(0,0,0,0.08);
}

.stButton > button {
  background: linear-gradient(135deg, #4A7BA7 0%, #2E4A6B 100%) !important;
  color: white !important;
  font-weight: 700 !important;
  font-size: 14px !important;
  padding: 12px 24px !important;
  border-radius: 12px !important;
  border: none !important;
  box-shadow: 0 4px 0 #1A2B3D, 0 8px 16px rgba(42, 123, 167, 0.3) !important;
  transition: all 0.2s ease !important;
  text-transform: uppercase;
  letter-spacing: 1px;
}

.stButton > button:hover {
  transform: translateY(-2px) !important;
  box-shadow: 0 6px 0 #1A2B3D, 0 12px 24px rgba(42, 123, 167, 0.4) !important;
}

.stButton > button:active {
  transform: translateY(2px) !important;
  box-shadow: 0 2px 0 #1A2B3D, 0 4px 8px rgba(42, 123, 167, 0.2) !important;
}

section[data-testid="stSidebar"] {
  background: linear-gradient(180deg, #F8FAFC 0%, #F1F5F9 100%);
  border-right: 3px solid #2E4A6B;
}

.stProgress > div > div > div > div {
  background: linear-gradient(90deg, #4A7BA7 0%, #2E4A6B 100%) !important;
}

hr { border-color: #2E4A6B !important; opacity: 0.3; }

[data-testid="stMetricLabel"] {
  font-size: 14px !important;
  font-weight: 600 !important;
  color: #64748B !important;
  text-transform: uppercase;
  letter-spacing: 0.5px;
}

.stCaption { color: #64748B !important; font-size: 13px !important; }

h2, h3 {
  font-family: 'Rajdhani', sans-serif !important;
  color: #0A1929 !important;
  font-weight: 700 !important;
}
</style>
""",
    unsafe_allow_html=True,
)

# =============================================================================
# SQLITE (Option A): safe migration + atomic writes
# =============================================================================
def db_conn() -> sqlite3.Connection:
    conn = sqlite3.connect(DB_FILE, check_same_thread=False)
    conn.execute("PRAGMA journal_mode=WAL;")  # better concurrency
    conn.execute("PRAGMA synchronous=NORMAL;")
    return conn


def make_event_id(rm_id: str, account_id: str, action_date: str, ts: str) -> str:
    # deterministic-ish unique key for dedup
    return f"{rm_id}|{account_id}|{action_date}|{ts}"


def init_db():
    """
    Option A:
    - Create base table if missing
    - Detect existing columns
    - ALTER TABLE to add missing columns
    - Create indexes afterwards
    """
    with db_conn() as conn:
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS actions (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                timestamp TEXT NOT NULL,
                account_id TEXT NOT NULL,
                rm_id TEXT NOT NULL,
                outcome TEXT NOT NULL,
                note TEXT
            )
            """
        )

        cols = pd.read_sql_query("PRAGMA table_info(actions);", conn)["name"].tolist()

        if "action_date" not in cols:
            conn.execute("ALTER TABLE actions ADD COLUMN action_date TEXT;")
            conn.execute(
                "UPDATE actions SET action_date = substr(timestamp, 1, 10) WHERE action_date IS NULL;"
            )

        if "next_action" not in cols:
            conn.execute("ALTER TABLE actions ADD COLUMN next_action TEXT;")

        if "promise_date" not in cols:
            conn.execute("ALTER TABLE actions ADD COLUMN promise_date TEXT;")

        if "event_id" not in cols:
            conn.execute("ALTER TABLE actions ADD COLUMN event_id TEXT;")

        conn.execute("CREATE INDEX IF NOT EXISTS idx_actions_account ON actions(account_id);")
        conn.execute("CREATE INDEX IF NOT EXISTS idx_actions_rm_date ON actions(rm_id, action_date);")
        conn.execute("CREATE UNIQUE INDEX IF NOT EXISTS ux_actions_event_id ON actions(event_id);")


def save_action_sqlite(
    account_id: str,
    rm_id: str,
    outcome: str,
    next_action: str,
    promise_date,
    note: str,
):
    init_db()
    ts = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    action_date = str(date.today())
    pdate = str(promise_date) if promise_date else ""
    event_id = make_event_id(str(rm_id), str(account_id), action_date, ts)

    with db_conn() as conn:
        conn.execute(
            """
            INSERT OR IGNORE INTO actions
            (timestamp, action_date, account_id, rm_id, outcome, next_action, promise_date, note, event_id)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                ts,
                action_date,
                str(account_id),
                str(rm_id),
                str(outcome),
                str(next_action or ""),
                pdate,
                (note or "")[:200],
                event_id,
            ),
        )


def load_audit_trail_sqlite() -> pd.DataFrame:
    init_db()
    with db_conn() as conn:
        df = pd.read_sql_query(
            """
            SELECT id, timestamp, action_date, account_id, rm_id, outcome, next_action, promise_date, note
            FROM actions
            ORDER BY id DESC
            """,
            conn,
        )

    if not df.empty:
        df["timestamp"] = pd.to_datetime(df["timestamp"], errors="coerce")
        df["action_date"] = df["action_date"].fillna("").astype(str)
        df["account_id"] = df["account_id"].astype(str)
        df["rm_id"] = df["rm_id"].astype(str)
    return df


# =============================================================================
# DATA LOADING
# =============================================================================
@st.cache_data(ttl=60)
def load_data() -> pd.DataFrame:
    if not os.path.isfile(DATA_FILE):
        st.error(f"Cannot find input file: {DATA_FILE}")
        st.stop()

    try:
        df = pd.read_excel(DATA_FILE)
    except Exception as e:
        st.error(f"Cannot load {DATA_FILE}. Error: {e}")
        st.stop()

    required = [
        "account_id",
        "both_gates_triggered",
        "deterioration_days",
        "util_last",
        "gate2_trigger_count",
        "sector",
        "product_type",
        "exposure_band",
    ]

    for col in required:
        if col not in df.columns:
            if col in [
                "deterioration_days",
                "util_last",
                "gate2_trigger_count",
                "both_gates_triggered",
            ]:
                df[col] = 0
            else:
                df[col] = "Unknown"

    # Normalize types
    df["account_id"] = df["account_id"].astype(str)
    df["both_gates_triggered"] = (
        pd.to_numeric(df["both_gates_triggered"], errors="coerce").fillna(0).astype(int)
    )
    df["deterioration_days"] = pd.to_numeric(df["deterioration_days"], errors="coerce").fillna(0.0)
    df["util_last"] = pd.to_numeric(df["util_last"], errors="coerce").fillna(0.0)
    df["gate2_trigger_count"] = (
        pd.to_numeric(df["gate2_trigger_count"], errors="coerce").fillna(0).astype(int)
    )
    df["sector"] = df["sector"].fillna("Unknown").astype(str)
    df["product_type"] = df["product_type"].fillna("Unknown").astype(str)
    df["exposure_band"] = df["exposure_band"].fillna("Unknown").astype(str)

    return df


def calculate_exposure(df: pd.DataFrame) -> pd.DataFrame:
    out = df.copy()
    out["exposure_cr"] = out["exposure_band"].map(EXPOSURE_MAP).fillna(EXPOSURE_MAP["Unknown"])
    return out


def derive_priority(df: pd.DataFrame) -> pd.DataFrame:
    out = df.copy()

    if "priority_level" not in out.columns:

        def _priority(row):
            det = float(row.get("deterioration_days", 0) or 0)
            util = float(row.get("util_last", 0) or 0)
            signals = int(row.get("gate2_trigger_count", 0) or 0)
            if det > 5 or util > 85:
                return "High Priority"
            if signals >= 3 or det > 3:
                return "Medium Priority"
            return "Monitoring Only"

        out["priority_level"] = out.apply(_priority, axis=1)

    if "priority_reason" not in out.columns:

        def _reason(row):
            det = float(row.get("deterioration_days", 0) or 0)
            util = float(row.get("util_last", 0) or 0)
            signals = int(row.get("gate2_trigger_count", 0) or 0)
            if det > 5 or util > 85:
                return "Rule: det>5 OR util>85"
            if signals >= 3 or det > 3:
                return "Rule: signals>=3 OR det>3"
            return "Rule: monitoring"

        out["priority_reason"] = out.apply(_reason, axis=1)

    out["priority_level"] = out["priority_level"].fillna("Unknown").astype(str)
    out["priority_reason"] = out["priority_reason"].fillna("System derived").astype(str)
    return out


def calculate_portfolio_metrics(df: pd.DataFrame, actioned_accounts: list[str]) -> dict:
    df2 = calculate_exposure(df)
    total_portfolio = float(df2["exposure_cr"].sum())

    at_risk_df = df2[df2["both_gates_triggered"] == 1].copy()
    if actioned_accounts:
        at_risk_df = at_risk_df[~at_risk_df["account_id"].isin(actioned_accounts)]

    exposure_at_risk = float(at_risk_df["exposure_cr"].sum())
    safe_portfolio = total_portfolio - exposure_at_risk
    potential_savings = exposure_at_risk * float(RECOVERY_RATE_ASSUMPTION)

    return {
        "total_portfolio": total_portfolio,
        "exposure_at_risk": exposure_at_risk,
        "safe_portfolio": safe_portfolio,
        "potential_savings": potential_savings,
        "at_risk_count": int(len(at_risk_df)),
        "risk_percentage": (exposure_at_risk / total_portfolio * 100) if total_portfolio > 0 else 0.0,
    }


# =============================================================================
# SLA LOGIC (MVP)
# =============================================================================
def calculate_sla_status(account_id: str, priority_level: str, audit_df: pd.DataFrame) -> dict:
    # SLA days
    if priority_level == "High Priority":
        sla_days = 1
    elif priority_level == "Medium Priority":
        sla_days = 2
    else:
        sla_days = 3

    # MVP: flag date assumed today. In production: use actual flag_date in df.
    flag_date = date.today()
    sla_deadline = flag_date + pd.Timedelta(days=sla_days)

    action_logged = False
    action_date = None
    sla_met = None
    days_to_action = None

    if not audit_df.empty and "account_id" in audit_df.columns:
        # choose latest action for that account (any RM). for RM-specific SLA, filter by rm_id.
        rows = audit_df[audit_df["account_id"] == str(account_id)]
        if not rows.empty:
            action_logged = True
            action_date = pd.to_datetime(rows.iloc[0]["timestamp"], errors="coerce").date()  # df sorted desc
            sla_met = action_date <= sla_deadline
            days_to_action = (action_date - flag_date).days

    current_date = date.today()
    sla_breached = (current_date > sla_deadline) and (not action_logged)
    days_remaining = (sla_deadline - current_date).days if not action_logged else None

    return {
        "flag_date": flag_date,
        "sla_deadline": sla_deadline,
        "sla_days": sla_days,
        "action_logged": action_logged,
        "action_date": action_date,
        "sla_met": sla_met,
        "sla_breached": sla_breached,
        "days_to_action": days_to_action,
        "days_remaining": days_remaining,
    }


# =============================================================================
# CONTEXTUAL QUESTIONS
# =============================================================================
def get_contextual_questions(row: pd.Series):
    det = float(row.get("deterioration_days", 0) or 0)
    util = float(row.get("util_last", 0) or 0)
    conc = float(row.get("max_concentration", 0) or 0)

    if det > 5:
        primary, focus = "delay", "PAYMENT DELAYS"
    elif util > 85:
        primary, focus = "utilization", "HIGH UTILIZATION"
    elif conc > 60:
        primary, focus = "concentration", "CONCENTRATION RISK"
    else:
        primary, focus = "mixed", "MULTIPLE SIGNALS"

    if primary == "delay":
        questions = f"""
**Primary Risk: {focus}**

1. "What's causing these {det:.0f}-day payment delays?"
2. "When will payments normalize?"
"""
    elif primary == "utilization":
        questions = f"""
**Primary Risk: {focus}**

1. "Why has your limit usage jumped to {util:.0f}%?"
2. "Is this seasonal or a permanent increase?"
"""
    elif primary == "concentration":
        questions = f"""
**Primary Risk: {focus}**

1. "What's the payment status of your main customer?"
2. "Do you have plans to diversify your customer base?"
"""
    else:
        questions = f"""
**Primary Risk: {focus}**

1. "What changed in your business around 6 months ago?"
2. "What's the biggest challenge your business faces right now?"
"""
    return questions, primary, focus


# =============================================================================
# APP START
# =============================================================================
df = load_data()
df = derive_priority(df)
audit_df = load_audit_trail_sqlite()

# =============================================================================
# SIDEBAR
# =============================================================================
with st.sidebar:
    st.header("🎯 My Workspace")

    if "rm_id" not in st.session_state:
        st.session_state["rm_id"] = "RM_001"

    rm_id = st.text_input("RM ID", value=st.session_state["rm_id"])
    st.session_state["rm_id"] = rm_id

    st.divider()
    st.subheader("🔍 Filters")

    priority_options = st.multiselect(
        "Priority Level",
        options=["High Priority", "Medium Priority", "Monitoring Only"],
        default=["High Priority", "Medium Priority"],
        help="Filter accounts by priority level",
    )

    show_completed = st.checkbox("Show completed accounts", value=False)

    st.divider()
    st.subheader("📊 Today's Progress")

    today_str = str(date.today())
    actioned_accounts = []

    if not audit_df.empty and "action_date" in audit_df.columns:
        today_actions = audit_df[
            (audit_df["action_date"] == today_str) & (audit_df["rm_id"] == str(rm_id))
        ]
        unique_accounts = int(today_actions["account_id"].nunique())
        actioned_accounts = today_actions["account_id"].unique().tolist()
    else:
        unique_accounts = 0

    total_actionable = int((df["both_gates_triggered"] == 1).sum())
    if total_actionable > 0:
        progress = min(unique_accounts / total_actionable, 1.0)
        st.progress(progress)
        st.metric("Actioned", f"{unique_accounts} / {total_actionable}")

    st.divider()
    st.caption("Storage: SQLite audit trail (atomic writes)")

# =============================================================================
# HEADER & KPIs
# =============================================================================
st.markdown(
    """
<h1 style='font-family: Rajdhani, sans-serif; font-weight: 700; color: #0A1929;
           font-size: 48px; letter-spacing: 2px; text-shadow: 2px 2px 4px rgba(10, 25, 41, 0.2);'>
🛡️ <span style='color: #2E4A6B;'>ARBANT</span> Early Attention Workflow
</h1>
""",
    unsafe_allow_html=True,
)

st.markdown("### 📊 Queue Management & Action Logging")

metrics = calculate_portfolio_metrics(df, actioned_accounts)

col1, col2, col3, col4 = st.columns(4)

with col1:
    st.metric(
        "Portfolio Under Management",
        f"₹{metrics['total_portfolio']:.1f} Cr",
        delta="Stable",
        delta_color="normal",
    )

with col2:
    st.metric(
        "Exposure at Risk",
        f"₹{metrics['exposure_at_risk']:.1f} Cr",
        delta=f"{metrics['risk_percentage']:.1f}% of portfolio",
        delta_color="inverse",
    )

with col3:
    st.metric(
        "Potential Savings",
        f"₹{metrics['potential_savings']:.1f} Cr",
        delta=f"If actioned ({int(RECOVERY_RATE_ASSUMPTION*100)}% recovery)",
        delta_color="normal",
    )

with col4:
    st.metric(
        "Accounts Requiring Action",
        metrics["at_risk_count"],
        delta="High Priority",
        delta_color="inverse",
    )

st.divider()

# =============================================================================
# MAIN LAYOUT
# =============================================================================
col_left, col_right = st.columns([2.5, 1])

# =============================================================================
# LEFT: QUEUE
# =============================================================================
with col_left:
    st.subheader("🚨 Priority Action Queue")

    st.info(
        """
**📋 Today's Directive:** Contact all flagged accounts within 24 hours.
Each successful intervention protects significant portfolio exposure.
Use **Details** to interpret risk and **Log Action** to record outcome.
"""
    )

    action_df = df[df["both_gates_triggered"] == 1].copy()
    action_df = calculate_exposure(action_df)

    if priority_options:
        action_df = action_df[action_df["priority_level"].isin(priority_options)]

    if not show_completed and actioned_accounts:
        action_df = action_df[~action_df["account_id"].isin(actioned_accounts)]

    if action_df.empty:
        st.success("✅ All clear. No pending accounts in your queue.")
    else:
        action_df["urgency"] = action_df["deterioration_days"].fillna(0) * 0.6 + action_df[
            "util_last"
        ].fillna(0) * 0.4
        action_df = action_df.sort_values("urgency", ascending=False)

        for idx, (_, row) in enumerate(action_df.iterrows(), 1):
            account_id = str(row["account_id"])
            det = float(row["deterioration_days"])
            util = float(row["util_last"])
            signals = int(row["gate2_trigger_count"])
            exposure_cr = float(row["exposure_cr"])
            potential_save_cr = exposure_cr * float(RECOVERY_RATE_ASSUMPTION)

            if det > 5 or util > 85:
                rec = "🔴 CALL IMMEDIATELY"
            elif signals >= 3 or det > 3:
                rec = "🟡 CALL TODAY"
            else:
                rec = "📧 Email Reminder"

            sla_status = calculate_sla_status(account_id, row["priority_level"], audit_df)

            with st.container(border=True):
                # SLA warnings (MVP flag_date assumption)
                if sla_status["sla_breached"]:
                    st.error(f"⚠️ **SLA BREACHED**. No action logged within {sla_status['sla_days']} days.")
                elif sla_status["days_remaining"] is not None and sla_status["days_remaining"] == 0:
                    st.warning("⏰ **SLA DEADLINE TODAY**. Action by end of day or auto-escalate.")

                h1c, h2c = st.columns([3, 1])
                with h1c:
                    st.markdown(f"### {idx}. {account_id}")
                    st.caption(f"{row['sector']} | {row['product_type']}")
                with h2c:
                    if row["priority_level"] == "High Priority":
                        st.error("HIGH PRIORITY")
                    elif row["priority_level"] == "Medium Priority":
                        st.warning("MEDIUM PRIORITY")
                    else:
                        st.info("MONITOR")

                m1, m2, m3, m4 = st.columns(4)
                with m1:
                    st.metric("Delay", f"+{det:.1f}d")
                with m2:
                    st.metric("Util", f"{util:.0f}%")
                with m3:
                    st.metric("Signals", int(signals))
                with m4:
                    st.metric("Exposure", f"₹{exposure_cr:.2f} Cr")

                st.markdown(
                    f"""
<div style='background: linear-gradient(135deg, #FFF7ED 0%, #FFEDD5 100%);
            padding: 20px; border-radius: 12px; margin: 16px 0;
            border: 2px solid #FB923C;
            box-shadow: 0 4px 12px rgba(251, 146, 60, 0.2);'>
  <div style='display: grid; grid-template-columns: 1fr 1fr; gap: 20px;'>
    <div style='text-align: center;'>
      <div style='font-size: 32px; margin-bottom: 8px;'>⚠️</div>
      <div style='font-size: 12px; font-weight: 600; color: #9A3412;
                  text-transform: uppercase; letter-spacing: 1px; margin-bottom: 4px;'>
        Exposure at Risk
      </div>
      <div style='font-family: Rajdhani; font-size: 28px; font-weight: 700; color: #C2410C;'>
        ₹{exposure_cr:.2f} Cr
      </div>
    </div>
    <div style='text-align: center;'>
      <div style='font-size: 32px; margin-bottom: 8px;'>🛡️</div>
      <div style='font-size: 12px; font-weight: 600; color: #15803D;
                  text-transform: uppercase; letter-spacing: 1px; margin-bottom: 4px;'>
        Potential Save
      </div>
      <div style='font-family: Rajdhani; font-size: 28px; font-weight: 700; color: #16A34A;'>
        ₹{potential_save_cr:.2f} Cr
      </div>
    </div>
  </div>
</div>
""",
                    unsafe_allow_html=True,
                )

                st.caption(f"**Recommendation:** {rec}")
                st.caption(f"Priority rule: {row.get('priority_reason','System derived')}")

                b1, b2 = st.columns(2)
                with b1:
                    if st.button("📋 Details", key=f"btn_details_{account_id}_{idx}", use_container_width=True):
                        st.session_state[f"show_details_{account_id}"] = True
                with b2:
                    if st.button("📞 Log Action", key=f"btn_log_{account_id}_{idx}", use_container_width=True):
                        st.session_state[f"show_form_{account_id}"] = True

                # DETAILS
                if st.session_state.get(f"show_details_{account_id}", False):
                    with st.expander(f"📋 {account_id} Risk Details", expanded=True):
                        contextual_qs, primary_driver, _ = get_contextual_questions(row)

                        if primary_driver == "delay":
                            pattern = "**Liquidity stress** (not timing noise)"
                        elif primary_driver == "utilization":
                            pattern = "**Working capital pressure** (not growth)"
                        elif primary_driver == "concentration":
                            pattern = "**Counterparty dependency risk**"
                        else:
                            pattern = "**Concurrent stress signals**"

                        # SLA display
                        sla_days = 1 if row["priority_level"] == "High Priority" else (
                            2 if row["priority_level"] == "Medium Priority" else 3
                        )

                        top_col1, top_col2 = st.columns([3, 1])
                        with top_col1:
                            st.markdown("### 🔬 Risk Pattern")
                            st.error(pattern)
                        with top_col2:
                            st.markdown("### ⏱️ SLA")
                            if sla_days == 1:
                                st.error("**1 BUS DAY**")
                            elif sla_days == 2:
                                st.warning("**2 BUS DAYS**")
                            else:
                                st.info("**3 BUS DAYS**")

                            st.caption(f"Priority: {row['priority_level']}")
                            st.caption(f"Rule: {row.get('priority_reason','System derived')}")

                        # Removed: "Key Change" block (duplicative in this design)

                        col_confirm, col_escalate = st.columns(2)
                        with col_confirm:
                            st.markdown("### ✅ What to Confirm")
                            st.success(
                                """
• Delayed receivables  
• Working capital cycle change  
• Cash shortage vs prioritization
"""
                            )
                        with col_escalate:
                            st.markdown("### 🚨 Escalation Trigger")
                            st.error(
                                """
• No inflow date  
• Vague explanation  
• Continued partial payments
"""
                            )

                        st.markdown("---")
                        with st.expander("📚 Playbook: Call Script & Response Guide", expanded=False):
                            st.markdown("#### 📞 Call Script")
                            st.info(contextual_qs)

                            st.markdown("---")
                            st.markdown("#### 📊 How to Judge Response")

                            rc1, rc2, rc3 = st.columns(3)
                            with rc1:
                                st.success("**✅ GOOD SIGN**")
                                st.markdown(
                                    """
*"Main customer delayed, will pay Friday"*

External, temporary, has date

**Action:** Get written promise
"""
                                )
                            with rc2:
                                st.warning("**⚠️ CAUTION**")
                                st.markdown(
                                    """
*"Lost our biggest client"*

Permanent loss, uncertain recovery

**Action:** Request financials, limit cut
"""
                                )
                            with rc3:
                                st.error("**🔴 RED FLAG**")
                                st.markdown(
                                    """
*"Nothing wrong, just forgot"*

Denial, hiding truth

**Action:** Escalate immediately
"""
                                )

                        if st.button("Close", key=f"btn_close_{account_id}_{idx}"):
                            st.session_state[f"show_details_{account_id}"] = False

                # ACTION FORM
                if st.session_state.get(f"show_form_{account_id}", False):
                    with st.expander(f"✍️ Log Action: {account_id}", expanded=True):
                        with st.form(key=f"f_{account_id}_{idx}"):
                            fc1, fc2 = st.columns(2)

                            outcome = fc1.selectbox(
                                "Contact Outcome",
                                [
                                    "Contacted - Promise to Pay",
                                    "Contacted - Payment Plan",
                                    "No Response",
                                    "Dispute Raised",
                                    "Escalate to Credit",
                                ],
                            )
                            next_action = fc2.selectbox(
                                "Next Action",
                                [
                                    "Follow-up call",
                                    "Collect financials",
                                    "Reduce/Freeze limit",
                                    "Escalate to Credit",
                                    "Monitor",
                                ],
                            )

                            pdate = st.date_input("Promise Date (if any)", value=None)
                            note = st.text_input(
                                "Discovery Note (200 char max)",
                                max_chars=200,
                                placeholder="Customer says receivable delayed; expects inflow by Friday; will clear by ...",
                            )

                            submitted = st.form_submit_button("✅ Submit & Clear from Queue")
                            if submitted:
                                save_action_sqlite(account_id, rm_id, outcome, next_action, pdate, note)
                                st.session_state[f"show_form_{account_id}"] = False
                                st.session_state["just_saved"] = True

                # feedback + rerun outside button handler (controlled)
                if st.session_state.get("just_saved", False):
                    st.success("✅ Action saved. Queue and KPIs updated.")
                    st.session_state["just_saved"] = False
                    time.sleep(0.2)
                    st.rerun()

                st.divider()

# =============================================================================
# RIGHT: PORTFOLIO VISUALIZATION
# =============================================================================
with col_right:
    st.subheader("📊 Portfolio Impact")

    fig = go.Figure(
        data=[
            go.Pie(
                labels=["Safe Portfolio", "At Risk"],
                values=[metrics["safe_portfolio"], metrics["exposure_at_risk"]],
                hole=0.65,
                marker=dict(
                    colors=["#4CAF50", "#FF4444"],  # fixed to 6-digit hex
                    line=dict(color="#FFFFFF", width=3),
                ),
                textinfo="label+percent",
                textfont=dict(size=14, color="white", family="Rajdhani"),
                hovertemplate="<b>%{label}</b><br>₹%{value:.1f} Cr<br>%{percent}<extra></extra>",
                pull=[0.05, 0.1],
            )
        ]
    )

    fig.update_layout(
        showlegend=False,
        height=320,
        margin=dict(t=10, b=10, l=10, r=10),
        paper_bgcolor="rgba(0,0,0,0)",
        plot_bgcolor="rgba(0,0,0,0)",
        annotations=[
            dict(
                text=f'<b>₹{metrics["total_portfolio"]:.1f} Cr</b><br><span style="font-size:14px; color:#64748B;">Total Portfolio</span>',
                x=0.5,
                y=0.5,
                font=dict(size=24, color="#0A1929", family="Rajdhani"),
                showarrow=False,
            )
        ],
    )

    st.plotly_chart(fig, use_container_width=True)

    st.markdown(
        f"""
<div style='background: linear-gradient(135deg, #F0FDF4 0%, #DCFCE7 100%);
            padding: 16px; border-radius: 12px; margin-bottom: 12px;
            border-left: 6px solid #4CAF50;
            box-shadow: 0 4px 8px rgba(76, 175, 80, 0.2);'>
  <div style='display: flex; justify-content: space-between; align-items: center;'>
    <span style='font-weight: 600; color: #166534;'>✅ Safe Portfolio</span>
    <span style='font-family: Rajdhani; font-size: 24px; font-weight: 700; color: #15803D;'>
      ₹{metrics["safe_portfolio"]:.1f} Cr
    </span>
  </div>
</div>
""",
        unsafe_allow_html=True,
    )

    st.markdown(
        f"""
<div style='background: linear-gradient(135deg, #FEF2F2 0%, #FEE2E2 100%);
            padding: 16px; border-radius: 12px;
            border-left: 6px solid #FF4444;
            box-shadow: 0 4px 8px rgba(255, 68, 68, 0.2);'>
  <div style='display: flex; justify-content: space-between; align-items: center;'>
    <span style='font-weight: 600; color: #991B1B;'>⚠️ At Risk</span>
    <span style='font-family: Rajdhani; font-size: 24px; font-weight: 700; color: #DC2626;'>
      ₹{metrics["exposure_at_risk"]:.1f} Cr
    </span>
  </div>
</div>
""",
        unsafe_allow_html=True,
    )

    st.divider()

    st.info(
        """
**🎯 Your Impact:**

Every account you contact and resolve reduces the red zone.

**Goal:** Reduce at-risk exposure to **<5%** of total portfolio by end of week.

Your actions protect real portfolio value.
"""
    )

# =============================================================================
# FOOTER
# =============================================================================
st.divider()
st.caption(f"**ARBANT Early Attention Workflow vFinal** | RM: {rm_id} | {datetime.now().strftime('%Y-%m-%d %H:%M')}")
